import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from host.pipeline import pipeline


class PipelineTests(unittest.TestCase):
    def test_sequence_and_cleanup(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            for crop in [None, "cases.json", RuntimeError("SAM")]:
                with (
                    patch(
                        "host.pipeline.predict", side_effect=["apple_scab", "insufficient_image"]
                    ) as qwen,
                    patch("host.pipeline.segment", side_effect=[crop]),
                ):
                    events = pipeline(root, root, b"image", "attempt")
                    if isinstance(crop, Exception):
                        result = list(events)[-1]
                        self.assertEqual(result["first"], "apple_scab")
                        self.assertEqual(result["failed_stage"], "segmentation")
                        self.assertEqual(qwen.call_count, 1)
                    else:
                        result = list(events)
                        self.assertEqual(
                            result[-1]["second"], "insufficient_image" if crop else None
                        )
                        self.assertEqual(qwen.call_count, 2 if crop else 1)
                    self.assertEqual(list(root.iterdir()), [])

    def test_qwen_failures(self):
        with (
            tempfile.TemporaryDirectory() as path,
            patch(
                "host.pipeline.predict", side_effect=["apple_rust", TimeoutError(), RuntimeError()]
            ),
            patch("host.pipeline.segment", return_value="cases.json"),
        ):
            root = Path(path)
            result = list(pipeline(root, root, b"image", "attempt"))[-1]
            self.assertEqual(result["failed_stage"], "crop")
            self.assertEqual(result["first"], "apple_rust")
            self.assertRaises(RuntimeError, list, pipeline(root, root, b"image", "attempt"))
            self.assertEqual(list(root.iterdir()), [])

    def test_sam_exit_code_needs_explicit_no_leaf(self):
        import json
        import os

        from host.pipeline import segment

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, WSL_DISTRO="Ubuntu"),
        ):
            root = Path(directory)
            (root / "crops").mkdir()
            path = root / "crops" / "cases.json"
            with (
                patch("host.pipeline.windows_to_linux", return_value="/mnt/d/demo"),
                patch("host.pipeline.call", return_value=1),
            ):
                path.write_text(json.dumps([{"sam3_error": "no_leaf"}]))
                self.assertIsNone(segment(root, root))
                path.write_text(json.dumps([{"sam3_error": "RuntimeError"}]))
                self.assertRaises(RuntimeError, segment, root, root)


class HostStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_result_through_host(self):
        import httpx
        from backend import config, inference
        from backend.models import decide
        from host import server

        with (
            tempfile.TemporaryDirectory() as path,
            patch.object(server, "workspace", Path(path)),
            patch.object(server, "check", return_value=Path(path)),
            patch.object(config, "MODE", "host"),
            patch("host.pipeline.predict", side_effect=["apple_scab", TimeoutError()]),
            patch("host.pipeline.segment", return_value="cases.json"),
            patch.object(
                inference,
                "client",
                return_value=httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=server.app), base_url="http://test"
                ),
            ),
        ):
            stages = []
            result = await inference.run(
                b"image", "12345678-1234-1234-1234-123456789012", "success", stages.append
            )
            self.assertEqual(stages, ["original", "segmentation", "crop"])
            self.assertEqual(decide(*result), ("apple_scab", "fallback_crop"))
