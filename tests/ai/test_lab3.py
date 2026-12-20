"""CPU contract/regression tests. Stub generations are never experiment measurements."""

import asyncio
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import aiohttp
import yaml
from aiohttp.test_utils import TestClient, TestServer
from jsonschema import Draft202012Validator
from PIL import Image

from api.server import Service, create_app
from ml.contract import FALLBACK, PRIMARY, REVISION, Fault, profiles
from ml.models.baseline import validate
from ml.runtime import Runtime
from ml.tracing import Tracing
from ml.tracing.__main__ import dashboard

RESULT = {
    "status": "suspected_disease",
    "disease": "apple_scab",
    "observations": [],
    "alternatives": [],
    "next_photo": None,
}


class StubRuntime(Runtime):
    def __init__(self):
        super().__init__()
        self.calls = 0
        self.fault = None
        self.started = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()

    async def analyze(self, profile, crop, data, record):
        self.calls += 1
        self.started.set()
        await self.resume.wait()
        record({"prompt": "<test prompt>", "input_tokens": 20, "visual_tokens": 8})
        record({"generation_started": True})
        if self.fault:
            raise Fault(self.fault)
        record({"raw_answer": json.dumps(RESULT)})
        return {
            "result": RESULT,
            "execution": {
                "profile": profile.profile,
                "model_revision": profile.revision,
                "prompt_version": "test",
                "taxonomy_version": "test",
                "schema_version": "0.1.0",
                "input_tokens": 20,
                "visual_tokens": 8,
                "output_tokens": 10,
                "processing_ms": 1,
                "load_ms": 0,
            },
        }


class ContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.tracefile = self.directory / "spans.jsonl"
        self.runtime = StubRuntime()
        self.service = Service("test", Tracing(self.tracefile), self.runtime)
        self.client = TestClient(TestServer(create_app(self.service)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.headers = {"Authorization": "Bearer test"}
        stream = BytesIO()
        Image.new("RGB", (4, 4)).save(stream, "PNG")
        self.photo = stream.getvalue()
        self.spec = yaml.safe_load(Path("api/openapi.yaml").read_text(encoding="utf-8"))

    def check_schema(self, schema, item):
        Draft202012Validator(
            {"components": self.spec["components"], "$ref": "#/components/schemas/" + schema}
        ).validate(item)

    async def post(self, rid=None, data=None, extra=(), media="image/png", crop="apple"):
        form = aiohttp.FormData()
        for key, value in [("request_id", rid or str(uuid4())), ("crop", crop), *extra]:
            form.add_field(key, value)
        form.add_field(
            "image",
            BytesIO(self.photo if data is None else data),
            filename="PRIVATE.png",
            content_type=media,
        )
        r = await self.client.post("/v1/analyses", data=form, headers=self.headers)
        item = await r.json()
        self.check_schema("AnalysisResponse" if r.status == 200 else "ErrorEnvelope", item)
        return r.status, item

    async def test_health_models_and_auth(self):
        for route in ["/v1/health", "/v1/models"]:
            r = await self.client.get(route)
            self.assertEqual(r.status, 401)
            self.check_schema("ErrorEnvelope", await r.json())
        health = await (await self.client.get("/v1/health", headers=self.headers)).json()
        self.check_schema("Health", health)
        self.assertEqual(health["worker_state"], "unloaded")
        models = await (await self.client.get("/v1/models", headers=self.headers)).json()
        for p in models.values():
            self.check_schema("ModelProfile", p)
        self.assertFalse(models["fallback"]["qualified"])

    async def test_validation(self):
        for kwargs, code in [
            (dict(rid="123"), "INVALID_REQUEST"),
            (dict(data=b"corrupt"), "INVALID_IMAGE"),
            (dict(data=b"x" * (10 * 1024**2 + 1)), "INPUT_TOO_LARGE"),
            (dict(crop="pear"), "INVALID_REQUEST"),
            (dict(media="text/plain"), "UNSUPPORTED_MEDIA_TYPE"),
            (dict(extra=[("crop", "cherry")]), "INVALID_REQUEST"),
            (dict(extra=[("label", "apple_scab")]), "INVALID_REQUEST"),
            (dict(extra=[("profile", FALLBACK)]), "FALLBACK_NOT_QUALIFIED"),
            (dict(extra=[("parent_request_id", str(uuid4()))]), "INVALID_PARENT"),
        ]:
            with self.subTest(kwargs=list(kwargs), code=code):
                self.assertEqual((await self.post(**kwargs))[1]["error"]["code"], code)
        self.assertEqual(self.runtime.calls, 0)

    async def test_one_generation_busy_duplicate_and_dashboard(self):
        rid = str(uuid4())
        self.runtime.resume.clear()
        task = asyncio.create_task(self.post(rid))
        await asyncio.wait_for(self.runtime.started.wait(), 3)
        try:
            self.assertEqual((await self.post())[1]["error"]["code"], "BUSY")
            self.assertEqual((await self.post(rid))[1]["error"]["code"], "DUPLICATE_REQUEST")
            health = await (await self.client.get("/v1/health", headers=self.headers)).json()
            self.assertEqual(health["active_request_id"], rid)
        finally:
            self.runtime.resume.set()
        status, _ = await task
        self.assertEqual(status, 200)
        self.assertEqual(self.runtime.calls, 1)
        spans = [json.loads(s) for s in self.tracefile.read_text(encoding="utf8").splitlines()]
        spans = [s for s in spans if s["name"] != "agrocv.request_rejected"]
        self.assertEqual([s["name"] for s in spans], ["qwen.generate", "agrocv.analysis"])
        self.assertEqual(spans[0]["parent_id"], spans[1]["context"]["span_id"])
        self.assertEqual(spans[0]["attributes"]["raw_answer"], json.dumps(RESULT))
        self.assertNotIn("PRIVATE.png", str(spans))
        page = self.directory / "dashboard.html"
        dashboard(self.tracefile, page)
        self.assertIn("&lt;test prompt&gt;", page.read_text(encoding="utf8"))

    async def test_explicit_single_fallback(self):
        snapshot = self.directory / REVISION
        snapshot.mkdir()
        (snapshot / "config.json").touch()
        (snapshot / "model.safetensors").touch()
        self.service.profiles[FALLBACK] = replace(
            self.service.profiles[FALLBACK], path=snapshot, revision=REVISION, qualified=True
        )
        self.runtime.fault = "GPU_OOM"
        parent = str(uuid4())
        status, item = await self.post(parent)
        self.assertEqual(status, 503)
        self.assertTrue(item["error"]["fallback_available"])
        self.assertEqual(self.runtime.calls, 1)
        retry = [("profile", FALLBACK), ("parent_request_id", parent)]
        self.assertEqual(
            (await self.post(extra=retry, crop="cherry"))[1]["error"]["code"], "INVALID_PARENT"
        )
        self.assertEqual(
            (await self.post(extra=retry, data=self.photo + b"x"))[1]["error"]["code"],
            "INVALID_PARENT",
        )
        self.runtime.fault = None
        self.assertEqual((await self.post(extra=retry))[0], 200)
        self.assertEqual((await self.post(extra=retry))[1]["error"]["code"], "INVALID_PARENT")
        self.assertEqual(self.runtime.calls, 2)


class OutputTests(unittest.TestCase):
    def test_strict_q3(self):
        raw = json.dumps(RESULT)
        self.assertEqual(validate(raw, "apple", True), RESULT)
        for text, crop, eos in [
            (raw, "apple", False),
            (raw, "cherry", True),
            ('{"status":"other_or_unknown",' + raw[1:], "apple", True),
            (json.dumps(dict(RESULT, alternatives=["apple_scab"])), "apple", True),
            (json.dumps(dict(RESULT, alternatives=["apple_rust", "apple_rust"])), "apple", True),
            (json.dumps(dict(RESULT, status="other_or_unknown")), "apple", True),
            (
                json.dumps(dict(RESULT, observations=[{"description": "", "location": "x"}])),
                "apple",
                True,
            ),
        ]:
            with self.assertRaisesRegex(Fault, "OUTPUT_REJECTED"):
                validate(text, crop, eos)


class WatchdogTests(unittest.IsolatedAsyncioTestCase):
    async def test_load_and_inference_kill_subprocess(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / REVISION
            path.mkdir()
            (path / "config.json").touch()
            (path / "weights.safetensors").touch()
            profile = replace(profiles()[PRIMARY], path=path)
            for phase, expected in [
                ("load", "MODEL_LOAD_TIMEOUT"),
                ("generate", "INFERENCE_TIMEOUT"),
            ]:
                runtime = Runtime()
                script = "import time; time.sleep(20)"
                if phase == "generate":
                    script = "print('{\"ready\": {}}', flush=True); " + script
                processes = []

                async def start(_profile, runtime=runtime, script=script, processes=processes):
                    runtime.process = await asyncio.create_subprocess_exec(
                        sys.executable,
                        "-c",
                        script,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                    )
                    processes.append(runtime.process)

                with (
                    patch.object(runtime, "start", start),
                    patch("ml.runtime.LOAD_TIMEOUT", 0.3 if phase == "load" else 3),
                    patch("ml.runtime.INFERENCE_TIMEOUT", 0.1),
                ):
                    with self.assertRaisesRegex(Fault, expected):
                        await runtime.analyze(profile, "apple", b"data", lambda _: None)
                self.assertIsNone(runtime.loaded)
                self.assertIsNotNone(processes[0].returncode)
