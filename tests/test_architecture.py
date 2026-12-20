import re
import unittest
from pathlib import Path


class Boundaries(unittest.TestCase):
    def test_only_api_owns_sqlite(self):
        diagram = Path("docs/architecture/c4-container.puml").read_text(encoding="utf-8")
        edges = re.findall(r"Rel\(\s*(\w+)\s*,\s*(\w+)", diagram)
        self.assertEqual([src for src, dst in edges if dst == "diagnostics_db"], ["api"])
