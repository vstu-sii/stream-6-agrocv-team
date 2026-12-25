"""Lab 4, task 3: integration tests of critical paths (CPU only).

Run from repository root:
    python -m unittest discover -s tests -p test_critical_paths.py -v

Coverage:
  UC-01 / AC-01,03,04: HTTP -> decoder -> worker -> Q3 -> result/error.
  UC-02 / AC-08,09,10,15: distinct attempts; no duplicate evaluation.
  AC-22: auth, input limits, busy, explicit qualified fallback, watchdog.
  Delivery: SQLite transaction rollback, health and demo failure (optional web deps).

Only the neural network is replaced by a deterministic test double INSIDE a
real worker subprocess. This tests the real transport/protocol, validator and
error handling, not accuracy or GPU latency. The local OpenAPI contract differs
from PRD v3 (24 MP vs 40 MP; 20 s vs 120 s inference). Tests of implemented
limits follow OpenAPI; they do not prove PRD acceptance. UC-03 feedback,
persistent analysis attempts and integrated UI are not implemented in the
reviewed snapshot: AC-11--14,16,23 and end-to-end UI checks remain blocked.
See security-report-1.md for security defects; this file does not fix them.
"""

import asyncio
import hashlib
import importlib.util
import json
import os
import sqlite3
import struct
import sys
import tempfile
import unittest
import zlib
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import aiohttp
import yaml
from aiohttp.test_utils import TestClient, TestServer
from api.server import Service, create_app
from app.database import connect, initialize
from jsonschema import Draft202012Validator
from ml.contract import FALLBACK, MAX_BODY, MAX_FILE, PRIMARY, REVISION
from ml.runtime import Runtime
from ml.tracing import Tracing
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "critical-path-test-token"  # Isolated loopback test; not a production secret.
GREEN, RED, BLUE = (0, 180, 0), (180, 0, 0), (0, 0, 180)

# Run the real ml.worker.worker(), replacing only its Baseline class.
# Colors and failure modes are synthetic controls, not disease annotations.
CHILD = r"""
import json
import sys
import time
from ml import worker
from ml.contract import Fault
from ml.models.baseline import validate

mode = sys.argv[2]

class OutOfMemoryError(Exception):
    pass

class TestBaseline:
    def __init__(self, profile):
        self.profile = profile
        self.runtime = {}
        if mode == "load_stall":
            time.sleep(60)

    def generate(self, image, crop, emit):
        emit({"prompt": "synthetic fixture", "generation_started": True})
        if mode == "stall":
            time.sleep(60)
        if mode == "oom":
            raise OutOfMemoryError()
        if mode == "crash":
            raise RuntimeError("controlled worker failure")
        if mode == "context":
            raise Fault("CONTEXT_LIMIT")
        r, g, b = image.getpixel((0, 0))
        result = {
            "status": "suspected_disease", "disease": "apple_scab",
            "observations": [], "alternatives": [], "next_photo": None,
        }
        if r > g and r > b:
            result.update(status="insufficient_image", disease=None,
                          next_photo="Сделайте более чёткий снимок одного листа.")
        if b > r and b > g:
            result["disease"] = "not_in_taxonomy"
        raw = json.dumps(result, ensure_ascii=False)
        emit({"raw_answer": raw})
        result = validate(raw, crop, True)  # real Q3 gate
        execution = {
            "profile": self.profile.profile, "model_revision": self.profile.revision,
            "prompt_version": "cpu-test", "taxonomy_version": "cpu-test",
            "schema_version": "0.1.0", "input_tokens": 25, "visual_tokens": 12,
            "output_tokens": 10, "processing_ms": 0, "load_ms": 0,
        }
        return result, execution

worker.Baseline = TestBaseline
worker.worker(sys.argv[1], sys.stdin.buffer,
              lambda item: print(json.dumps(item, ensure_ascii=True), flush=True))
"""


class TestRuntime(Runtime):
    """Keep the real runtime watchdog and protocol; only change child entry point."""

    def __init__(self):
        super().__init__()
        self.mode = "normal"
        self.processes = []
        self.calls = []
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()

    async def start(self, profile):
        self.process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            CHILD,
            profile.profile,
            self.mode,
            cwd=ROOT,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=1024**2,
        )
        self.processes.append(self.process)

    async def analyze(self, profile, crop, data, record):
        self.calls.append((profile.profile, hashlib.sha256(data).hexdigest()))
        self.entered.set()
        await self.resume.wait()
        return await super().analyze(profile, crop, data, record)


def photo(color=GREEN, fmt="PNG"):
    stream = BytesIO()
    with Image.new("RGB", (16, 8), color) as image:
        image.save(stream, format=fmt)
    return stream.getvalue()


def oversized_dimensions():
    """A tiny PNG header asking for 42 MP: no enormous allocation in the client."""
    original = photo()
    ihdr = struct.pack(">II", 7000, 6000) + original[24:29]
    chunk = b"IHDR" + ihdr
    return (
        original[:8]
        + struct.pack(">I", 13)
        + chunk
        + struct.pack(">I", zlib.crc32(chunk))
        + original[33:]
    )


class CriticalMLPaths(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        env = {
            "HF_HUB_CACHE": str(self.directory / "cache"),
            "AGROCV_4B_SNAPSHOT": str(self.directory / "primary"),
            "AGROCV_4B_LOCAL_REVISION": REVISION,
            "AGROCV_2B_SNAPSHOT": str(self.directory / "fallback"),
            "AGROCV_2B_REVISION": REVISION,
            "AGROCV_2B_LOCAL_REVISION": REVISION,
            "AGROCV_2B_QUALIFIED_REVISION": "",
            "OTEL_TRACES_SAMPLER": "always_on",
        }
        env_patch = patch.dict(os.environ, env)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        for folder in ("primary", "fallback"):
            path = self.directory / folder
            path.mkdir()
            # Availability checks only. The child never loads these fake weights.
            (path / "config.json").write_text("{}", encoding="utf-8")
            (path / "test.safetensors").write_bytes(b"fixture, not model weights")
        load_patch = patch("ml.runtime.LOAD_TIMEOUT", 10)
        load_patch.start()
        self.addCleanup(load_patch.stop)
        inference_patch = patch("ml.runtime.INFERENCE_TIMEOUT", 10)
        inference_patch.start()
        self.addCleanup(inference_patch.stop)
        self.runtime = TestRuntime()
        self.tracefile = self.directory / "spans.jsonl"
        self.service = Service(TOKEN, Tracing(self.tracefile), self.runtime)
        self.client = TestClient(TestServer(create_app(self.service)))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()
        self.headers = {"Authorization": f"Bearer {TOKEN}"}
        self.spec = yaml.safe_load((ROOT / "api/openapi.yaml").read_text(encoding="utf-8"))

    def check_schema(self, schema, body):
        Draft202012Validator(
            {"components": self.spec["components"], "$ref": "#/components/schemas/" + schema}
        ).validate(body)

    async def post(
        self,
        *,
        data=None,
        media="image/png",
        rid=None,
        crop="apple",
        extra=(),
        auth=True,
        include_image=True,
    ):
        rid = rid or str(uuid4())
        form = aiohttp.FormData(default_to_multipart=True)
        for key, value in [("request_id", rid), ("crop", crop), *extra]:
            form.add_field(key, value)
        if include_image:
            form.add_field(
                "image",
                BytesIO(photo() if data is None else data),
                filename="fixture.img",
                content_type=media,
            )
        awaitable = self.client.post(
            "/v1/analyses", data=form, headers=self.headers if auth else {}
        )
        async with awaitable as response:
            body = await response.json()
            self.check_schema(
                "AnalysisResponse" if response.status == 200 else "ErrorEnvelope", body
            )
            return response.status, body

    def assert_error(self, response, status, code):
        actual, body = response
        self.assertEqual(actual, status)
        self.assertEqual(body["error"]["code"], code)
        self.assertNotIn("result", body)
        self.assertNotIn("execution", body)
        self.assertTrue(body["error"]["message"])
        return body

    async def health(self):
        async with self.client.get("/v1/health", headers=self.headers) as response:
            self.assertEqual(response.status, 200)
            result = await response.json()
            self.check_schema("Health", result)
            return result

    async def test_uc01_valid_result_and_trace_share_attempt_id(self):
        rid = str(uuid4())
        status, body = await self.post(rid=rid)
        self.assertEqual(status, 200)
        self.assertEqual(body["request_id"], rid)
        self.assertEqual(body["result"]["disease"], "apple_scab")
        self.assertEqual(body["execution"]["prompt_version"], "cpu-test")
        self.assertEqual(len(self.runtime.calls), 1)
        self.assertEqual(len(self.runtime.processes), 1)
        self.assertIsNone((await self.health())["active_request_id"])
        self.assertEqual((await self.health())["worker_state"], "ready")
        self.service.traces.provider.force_flush()
        self.service.traces.file.flush()
        spans = [
            json.loads(line) for line in self.tracefile.read_text(encoding="utf-8").splitlines()
        ]
        analysis = [s for s in spans if s["name"] == "agrocv.analysis"]
        generation = [s for s in spans if s["name"] == "qwen.generate"]
        self.assertEqual(len(analysis), 1)
        self.assertEqual(len(generation), 1)
        for span in (analysis[0], generation[0]):
            self.assertEqual(span["attributes"]["request_id"], rid)
            self.assertEqual(span["attributes"]["attempt_id"], body["attempt_id"])
        self.assertEqual(generation[0]["parent_id"], analysis[0]["context"]["span_id"])

    async def test_uc01_bad_quality_is_refusal_not_disease(self):
        status, body = await self.post(data=photo(RED))
        self.assertEqual(status, 200)
        result = body["result"]
        self.assertEqual(result["status"], "insufficient_image")
        self.assertIsNone(result["disease"])
        self.assertTrue(result["next_photo"])
        self.assertEqual(len(self.runtime.calls), 1)

    async def test_uc01_q3_rejects_bad_model_output_then_worker_recovers(self):
        self.assert_error(await self.post(data=photo(BLUE)), 500, "OUTPUT_REJECTED")
        self.assertEqual((await self.health())["worker_state"], "ready")
        self.assertEqual(len(self.runtime.calls), 1)
        status, good = await self.post()
        self.assertEqual(status, 200)
        self.assertEqual(good["result"]["disease"], "apple_scab")
        self.assertEqual(len(self.runtime.calls), 2)
        self.assertEqual(len(self.runtime.processes), 1)  # no hidden restart

    async def test_uc02_new_photo_gets_new_attempt_and_never_old_result(self):
        a_id, b_id = str(uuid4()), str(uuid4())
        s1, a = await self.post(rid=a_id)
        s2, b = await self.post(rid=b_id, data=photo(RED))
        self.assertEqual((s1, s2), (200, 200))
        self.assertEqual((a["request_id"], b["request_id"]), (a_id, b_id))
        self.assertNotEqual(a["attempt_id"], b["attempt_id"])
        self.assertIsNone(b["result"]["disease"])
        self.assertNotEqual(a["result"], b["result"])
        self.assertNotEqual(self.runtime.calls[0][1], self.runtime.calls[1][1])
        self.assertEqual(len(self.runtime.processes), 1)

    async def test_uc02_retry_or_conflicting_photo_never_reruns_worker(self):
        rid = str(uuid4())
        status, body = await self.post(rid=rid)
        self.assertEqual(status, 200)
        before = dict(self.service.registry[rid])
        for data in (photo(), photo(RED)):
            with self.subTest(data_sha=hashlib.sha256(data).hexdigest()):
                failure = self.assert_error(
                    await self.post(rid=rid, data=data), 409, "DUPLICATE_REQUEST"
                )
                self.assertEqual(failure["request_id"], body["request_id"])
                self.assertIsNone(failure["attempt_id"])
        self.assertEqual(len(self.runtime.calls), 1)
        self.assertEqual(self.service.registry[rid], before)

    async def test_unauthorized_request_never_calls_worker(self):
        self.assert_error(await self.post(auth=False), 401, "UNAUTHORIZED")
        self.assertEqual(self.runtime.calls, [])
        self.assertEqual(self.runtime.processes, [])
        self.assertEqual(self.service.registry, {})

    async def test_invalid_uploads_do_not_reach_worker_and_api_recovers(self):
        for kwargs, status, code in (
            ({"include_image": False}, 400, "INVALID_REQUEST"),
            ({"data": b""}, 422, "INVALID_IMAGE"),
            ({"data": b"broken file"}, 422, "INVALID_IMAGE"),
            ({"media": "text/plain"}, 415, "UNSUPPORTED_MEDIA_TYPE"),
            ({"crop": "unsupported"}, 400, "INVALID_REQUEST"),
        ):
            with self.subTest(kwargs=kwargs):
                self.assert_error(await self.post(**kwargs), status, code)
        self.assertEqual(self.runtime.calls, [])
        self.assertEqual(self.runtime.processes, [])
        self.assertIsNone((await self.health())["active_request_id"])
        self.assertEqual((await self.post(data=photo(fmt="JPEG"), media="image/jpeg"))[0], 200)

    async def test_byte_body_and_pixel_limits_before_worker(self):
        self.assert_error(await self.post(data=b"x" * (MAX_FILE + 1)), 413, "INPUT_TOO_LARGE")
        self.assert_error(await self.post(data=b"x" * (MAX_BODY + 1)), 413, "INPUT_TOO_LARGE")
        self.assert_error(await self.post(data=oversized_dimensions()), 413, "INPUT_TOO_LARGE")
        self.assert_error(await self.post(crop="x" * 101), 400, "INVALID_REQUEST")
        self.assertEqual(self.runtime.calls, [])
        self.assertEqual(self.runtime.processes, [])
        self.assertIsNone((await self.health())["active_request_id"])

    async def test_busy_rejects_second_request_then_allows_next(self):
        rid = str(uuid4())
        self.runtime.resume.clear()
        pending = asyncio.create_task(self.post(rid=rid))
        try:
            await asyncio.wait_for(self.runtime.entered.wait(), timeout=5)
            self.assertEqual((await self.health())["active_request_id"], rid)
            self.assert_error(await self.post(), 409, "BUSY")
            self.assert_error(await self.post(rid=rid), 409, "DUPLICATE_REQUEST")
            self.assertEqual(len(self.runtime.calls), 1)
        finally:
            self.runtime.resume.set()
            status, _ = await pending
        self.assertEqual(status, 200)
        self.assertIsNone((await self.health())["active_request_id"])
        self.assertEqual((await self.post())[0], 200)
        self.assertEqual(len(self.runtime.calls), 2)

    async def test_missing_weights_fail_closed_without_starting_child(self):
        (self.directory / "primary" / "test.safetensors").unlink()
        failure = self.assert_error(await self.post(), 503, "MODEL_UNAVAILABLE")
        self.assertFalse(failure["error"]["fallback_available"])
        self.assertEqual(self.runtime.processes, [])
        self.assertIsNone((await self.health())["active_request_id"])

    async def test_unqualified_fallback_is_not_started_even_with_local_files(self):
        self.assert_error(
            await self.post(extra=(("profile", FALLBACK),)), 409, "FALLBACK_NOT_QUALIFIED"
        )
        self.assertEqual(self.runtime.calls, [])
        self.assertEqual(self.runtime.processes, [])

    async def test_oom_only_offers_qualified_fallback_and_requires_explicit_retry(self):
        self.service.profiles[FALLBACK] = replace(self.service.profiles[FALLBACK], qualified=True)
        rid = str(uuid4())
        self.runtime.mode = "oom"
        failure = self.assert_error(await self.post(rid=rid), 503, "GPU_OOM")
        self.assertTrue(failure["error"]["fallback_available"])
        self.assertEqual(len(self.runtime.calls), 1)
        self.assertIsNotNone(self.runtime.processes[0].returncode)
        self.assertIsNone((await self.health())["active_request_id"])
        extra = (("profile", FALLBACK), ("parent_request_id", rid))
        self.assert_error(await self.post(data=photo(RED), extra=extra), 409, "INVALID_PARENT")
        self.assertEqual(len(self.runtime.calls), 1)
        self.runtime.mode = "normal"
        status, response = await self.post(extra=extra)
        self.assertEqual(status, 200)
        self.assertEqual(response["parent_request_id"], rid)
        self.assertEqual(response["execution"]["profile"], FALLBACK)
        self.assert_error(await self.post(extra=extra), 409, "INVALID_PARENT")
        self.assertEqual([x[0] for x in self.runtime.calls], [PRIMARY, FALLBACK])

    async def test_context_limit_is_error_not_diagnosis_or_auto_fallback(self):
        self.runtime.mode = "context"
        failure = self.assert_error(await self.post(), 422, "CONTEXT_LIMIT")
        self.assertFalse(failure["error"]["fallback_available"])
        self.assertEqual(len(self.runtime.calls), 1)
        self.assertEqual(len(self.runtime.processes), 1)

    async def test_inference_watchdog_kills_worker_and_next_request_recovers(self):
        self.runtime.mode = "stall"
        with patch("ml.runtime.INFERENCE_TIMEOUT", 0.1):
            self.assert_error(await self.post(), 504, "INFERENCE_TIMEOUT")
        self.assertEqual(len(self.runtime.calls), 1)
        self.assertIsNotNone(self.runtime.processes[0].returncode)
        self.assertEqual((await self.health())["worker_state"], "unloaded")
        self.assertIsNone((await self.health())["active_request_id"])
        self.runtime.mode = "normal"
        self.assertEqual((await self.post())[0], 200)
        self.assertEqual(len(self.runtime.processes), 2)

    async def test_load_watchdog_kills_worker_before_new_attempt(self):
        self.runtime.mode = "load_stall"
        with patch("ml.runtime.LOAD_TIMEOUT", 0.5):
            self.assert_error(await self.post(), 504, "MODEL_LOAD_TIMEOUT")
        self.assertEqual(len(self.runtime.calls), 1)
        self.assertIsNotNone(self.runtime.processes[0].returncode)
        self.assertIsNone((await self.health())["active_request_id"])
        self.runtime.mode = "normal"
        self.assertEqual((await self.post())[0], 200)
        self.assertEqual(len(self.runtime.processes), 2)

    async def test_worker_crash_is_not_healthy_result_and_recovers(self):
        self.runtime.mode = "crash"
        self.assert_error(await self.post(), 500, "INFERENCE_FAILED")
        self.assertEqual(len(self.runtime.calls), 1)
        self.assertIsNotNone(self.runtime.processes[0].returncode)
        self.assertIsNone((await self.health())["active_request_id"])
        self.runtime.mode = "normal"
        self.assertEqual((await self.post())[0], 200)


class CriticalStorage(unittest.TestCase):
    """Real SQLite, not proof that ML attempts are wired into the database."""

    def test_partial_write_rolls_back_photo_and_diagnosis_together(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "db.sqlite"
            initialize(path)
            with self.assertRaises(sqlite3.IntegrityError), connect(path) as db:
                cursor = db.execute(
                    "INSERT INTO photos(content_type,size_bytes) VALUES('image/png',100)"
                )
                db.execute(
                    "INSERT INTO diagnoses(photo_id,plant_id,result,model_version)"
                    " VALUES(?,999,'synthetic','test')",
                    (cursor.lastrowid,),
                )
            with connect(path) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM photos").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM diagnoses").fetchone(), (0,))
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])


# The existing CPU CI installs ml/requirements.txt, not FastAPI/httpx.
# Therefore the Delivery-specific tests run when web test dependencies are installed;
# otherwise unittest reports explicit skips rather than claiming success.
HAS_WEB = all(importlib.util.find_spec(name) is not None for name in ("fastapi", "httpx"))


@unittest.skipUnless(HAS_WEB, "Delivery tests need FastAPI + httpx; see requirements.txt")
class CriticalDelivery(unittest.TestCase):
    def setUp(self):
        from app.main import app
        from fastapi.testclient import TestClient as WebClient

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "delivery.sqlite"
        patcher = patch("app.main.DATABASE_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = self.enterContext(WebClient(app))

    def test_stub_never_claims_analysis_and_busy_returns_error(self):
        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertEqual(root.json()["model"], "stub")
        response = self.client.post("/v1/diagnose", json={"image": "not-a-real-photo"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["stub"])
        self.assertIn("не анализировалось", response.json()["message"])
        self.assertNotIn("result", response.json())
        busy = self.client.post("/v1/diagnose?busy=true")
        self.assertEqual(busy.status_code, 409)
        self.assertEqual(busy.json()["detail"]["code"], "BUSY")

    def test_health_detects_unavailable_database_then_recovers(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        self.path.unlink()
        self.assertEqual(self.client.get("/healthz").status_code, 503)
        initialize(self.path)
        self.assertEqual(self.client.get("/healthz").status_code, 200)

    def test_reference_list_reflects_real_storage_and_hides_inactive_rows(self):
        response = self.client.get("/v1/drugs")
        self.assertEqual(response.status_code, 200)
        ids = [row["id"] for row in response.json()]
        self.assertGreaterEqual(len(ids), 1)
        with connect(self.path) as db:
            db.execute("UPDATE drugs SET is_active=0 WHERE id=?", (ids[0],))
        current = self.client.get("/v1/drugs")
        self.assertEqual(current.status_code, 200)
        self.assertNotIn(ids[0], [row["id"] for row in current.json()])


if __name__ == "__main__":
    unittest.main()
