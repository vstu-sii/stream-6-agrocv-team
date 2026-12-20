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
                        self.assertRaises(RuntimeError, list, events)
                    else:
                        result = list(events)
                        self.assertEqual(
                            result[-1]["second"], "insufficient_image" if crop else None
                        )
                        self.assertEqual(qwen.call_count, 2 if crop else 1)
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
