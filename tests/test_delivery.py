import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import httpx
from backend import config, inference
from backend.guards import InvalidEvent, Stream
from backend.limits import BudgetExceeded, usage
from backend.main import app
from fastapi.testclient import TestClient
from scripts import release_agent as agent
from tests.test_api import upload, wait

COUNTS = dict(input_tokens=3712, visual_tokens=3000, output_tokens=384)


class Delivery(unittest.TestCase):
    def test_bad_release_is_not_redeployed_every_poll(self):
        rejected = set()
        with (
            patch.object(agent, "latest", return_value=("a" * 40, "id")),
            patch.object(agent, "current", return_value=None),
            patch.object(agent, "download"),
            patch.object(agent, "promote", side_effect=RuntimeError) as promote,
        ):
            self.assertRaises(RuntimeError, agent.sync, rejected)
            agent.sync(rejected)
            promote.assert_called_once()

    def test_successful_channel(self):
        rev = "b" * 40
        with (
            patch.object(agent, "docker"),
            patch.object(agent, "inspect", side_effect=[rev, "id", rev, "id", rev]),
            patch.object(agent, "current", return_value=None),
            patch.object(agent, "promote") as promote,
        ):
            agent.sync()
            promote.assert_called_once_with(rev, None)

    def test_bad_staging_leaves_prod_untouched(self):
        apply = Mock(side_effect=RuntimeError)
        self.assertRaises(RuntimeError, agent.promote, "new", "old", apply)
        apply.assert_called_once_with("staging", "new")

    def test_bad_prod_restores_previous(self):
        apply = Mock(side_effect=[None, RuntimeError, None])
        self.assertRaises(RuntimeError, agent.promote, "new", "old", apply)
        self.assertEqual(
            apply.call_args_list, [call("staging", "new"), call("prod", "new"), call("prod", "old")]
        )

    def test_invalid_channel(self):
        with patch.object(agent, "docker", return_value="invalid"):
            self.assertRaises(ValueError, agent.latest)

    def test_mixed_pair_never_promoted(self):
        rev = "a" * 40
        with (
            patch.object(agent, "docker"),
            patch.object(agent, "current", return_value=None),
            patch.object(agent, "latest", return_value=(rev, "id")),
            patch.object(agent, "inspect", side_effect=[rev, "id", "b" * 40]),
            patch.object(agent, "promote") as promote,
        ):
            self.assertRaises(RuntimeError, agent.sync)
            promote.assert_not_called()

    def test_token_bounds(self):
        self.assertEqual(usage(COUNTS), 4096)
        for key, value in [
            ("input_tokens", 3713),
            ("visual_tokens", 3713),
            ("output_tokens", 385),
            ("output_tokens", True),
            ("input_tokens", -1),
        ]:
            self.assertRaises(BudgetExceeded, usage, {**COUNTS, key: value})

    def test_tools_and_replays(self):
        stream = Stream()
        stream.accept({"stage": "original"})
        stream.accept({"usage": COUNTS})
        for item in [
            {"stage": "crop"},
            {"stage": "original"},
            {"usage": COUNTS},
            {"first": "apple_scab", "second": None, "tool": "write_feedback"},
            {"first": "delete", "second": None},
        ]:
            self.assertRaises(InvalidEvent, stream.accept, item)


class Operations(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DATABASE_PATH", root / "test.db"))
        self.enterContext(patch.object(config, "MODE", "mock"))
        self.enterContext(patch.dict(os.environ, MOCK_DELAY="0"))
        self.client = self.enterContext(TestClient(app))
        self.client.post("/v1/session").raise_for_status()

    def diagnose(self):
        uid = upload(self.client).json()["id"]
        result = wait(self.client, "/v1/diagnoses/" + uid)
        ops = self.client.get("/v1/ops").json()
        self.assertEqual(ops["traces"][0]["id"], uid)
        self.assertNotIn(self.client.cookies["agrocv"], json.dumps(ops))
        return result, ops

    def host(self, events):
        body = "".join(json.dumps(e) + "\n" for e in events)
        self.enterContext(patch.object(config, "MODE", "host"))
        self.enterContext(
            patch.object(
                inference,
                "client",
                return_value=httpx.AsyncClient(
                    base_url="http://test",
                    transport=httpx.MockTransport(lambda req: httpx.Response(200, text=body)),
                ),
            )
        )
        return self.diagnose()

    def test_mock_and_feedback(self):
        result, ops = self.diagnose()
        self.assertIsNone(ops["tokens"])
        self.assertEqual(len(ops["traces"][0]["spans"]), 3)
        url = "/v1/diagnoses/" + ops["traces"][0]["id"] + "/feedback"
        self.assertEqual(
            self.client.post(url, json={"helpful": True, "tool": "run"}).status_code, 422
        )
        self.client.cookies.clear()
        self.assertEqual(self.client.post(url, json={"helpful": True}).status_code, 401)

    def test_double_pass(self):
        result, ops = self.host(
            [
                {"stage": "original"},
                {"usage": COUNTS},
                {"stage": "segmentation"},
                {"stage": "crop"},
                {"usage": COUNTS},
                {"first": "apple_scab", "second": "apple_rust"},
            ]
        )
        self.assertEqual(result["source"], "crop")
        self.assertEqual(ops["tokens"], 8192)
        self.assertIn("TOKEN_HIGH", ops["traces"][0]["alerts"])

    def test_legacy_host(self):
        result, ops = self.host([{"stage": "original"}, {"first": "apple_scab", "second": None}])
        self.assertEqual(result["source"], "original")
        self.assertIn("USAGE_MISSING", ops["traces"][0]["alerts"])

    def test_excess(self):
        result, ops = self.host(
            [
                {"stage": "original"},
                {"usage": dict(COUNTS, output_tokens=385)},
                {"first": "apple_scab", "second": None},
            ]
        )
        self.assertEqual(result["state"], "failed")
        self.assertIn("TOKEN_LIMIT", ops["traces"][0]["alerts"])
