import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend import config
from backend.database import purge
from backend.main import app, store
from fastapi.testclient import TestClient
from PIL import Image


def picture():
    data = io.BytesIO()
    Image.new("RGB", (20, 20), "green").save(data, "PNG")
    return data.getvalue()


def upload(client, scenario="success", key=None, data=None):
    return client.post(
        "/v1/diagnoses",
        params={"request_id": key or str(uuid4()), "scenario": scenario},
        content=picture() if data is None else data,
        headers={"content-type": "image/png"},
    )


def wait(client, url):
    for _ in range(120):
        response = client.get(url)
        response.raise_for_status()
        row = response.json()
        if row["state"] != "running":
            return row
        time.sleep(0.05)
    raise TimeoutError()


class ApiTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(config, "DATABASE_PATH", Path(folder) / "test.db"))
        self.enterContext(patch.object(config, "MODE", "mock"))
        self.enterContext(patch.dict(os.environ, MOCK_DELAY="0.03"))
        self.client = self.enterContext(TestClient(app))
        self.client.post("/v1/session").raise_for_status()

    def test_outcomes(self):
        for scenario, source in [
            ("success", "crop"),
            ("healthy", "crop"),
            ("no_leaf", "original"),
            ("blur", "retake"),
            ("uncertain", "retake"),
            ("error", None),
            ("crop_error", "fallback_crop"),
            ("sam_error", "fallback_segmentation"),
        ]:
            with self.subTest(scenario=scenario):
                response = upload(self.client, scenario)
                self.assertEqual(response.status_code, 202)
                url = "/v1/diagnoses/" + response.json()["id"]
                row = wait(self.client, url)
                self.assertEqual(row["source"], source)
                self.assertEqual(row["state"], "completed" if source else "failed")
                self.assertEqual(bool(row["warning"]), scenario in ("crop_error", "sam_error"))
                if scenario in ("success", "crop_error", "sam_error"):
                    self.assertIn("парша", row["result"])
                if not source:
                    self.assertIsNone(row["result"])
                status = self.client.post(url + "/feedback", json={"helpful": True})
                self.assertEqual(status.status_code, 200 if source else 409)

    def test_session_and_busy(self):
        key = str(uuid4())
        with patch.dict(os.environ, MOCK_DELAY="0.15"):
            uid = upload(self.client, key=key).json()["id"]
            self.assertEqual(upload(self.client, key=key).json()["id"], uid)
            self.assertEqual(upload(self.client).status_code, 409)
            with store() as db:
                db.execute("UPDATE sessions SET expires=0")
            url = "/v1/diagnoses/" + uid
            self.assertEqual(wait(self.client, url)["state"], "completed")
        with store() as db:
            self.assertGreater(
                db.execute("SELECT expires-unixepoch() FROM sessions").fetchone()[0], 295
            )
        self.client.cookies.clear()
        self.assertEqual(self.client.get(url).status_code, 401)
        self.client.post("/v1/session")
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_validation(self):
        self.assertEqual(upload(self.client, data=b"not a png").status_code, 422)
        self.assertEqual(upload(self.client, data=bytes(10485761)).status_code, 413)
        self.assertEqual(len(self.client.get("/v1/drugs").json()), 5)
        with store() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM photos").fetchone()[0], 0)

    def test_retention(self):
        url = "/v1/diagnoses/" + upload(self.client).json()["id"]
        wait(self.client, url)
        self.client.post(url + "/feedback", json={"helpful": False})
        with store() as db:
            db.execute("UPDATE sessions SET expires=0")
            db.execute("UPDATE diagnoses SET created_at='2001-01-01'")
            db.execute("UPDATE photos SET uploaded_at='2001-01-01'")
            purge(db)
            for table in ("feedback", "sessions", "photos", "diagnoses"):
                self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)
