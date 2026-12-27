"""Exercise the merged AI API and trace writer without loading model weights."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from experiments.lab3_pipeline import evaluate
from host.pipeline import predict
from tests.test_lab3 import StubRuntime


class AiIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_real_transport_with_stub_generation(self):
        uid = str(uuid4())
        runtime = StubRuntime()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "cases.json"
            manifest.write_text(
                json.dumps(
                    [
                        {
                            "id": uid,
                            "crop": "apple",
                            "label": "other_or_unknown",
                            "image": str(Path("test_apple.png").resolve()),
                        }
                    ]
                ),
                encoding="utf-8",
            )
            output = root / "original" / "full-frame"
            with patch("api.server.Runtime", return_value=runtime):
                self.assertEqual(await evaluate(manifest, output, 1), 0)
            self.assertEqual(runtime.calls, 1)
            self.assertFalse((output / "session.token").exists())
            self.assertTrue((output / "traces.jsonl").stat().st_size)
            with (
                patch("host.pipeline.call", return_value=0),
                patch.dict("os.environ", QWEN_PYTHON="python"),
            ):
                counts = {}
                self.assertEqual(
                    predict(root, manifest, root / "original", uid, counts), "apple_scab"
                )
                self.assertEqual(counts, dict(input_tokens=20, visual_tokens=8, output_tokens=10))
