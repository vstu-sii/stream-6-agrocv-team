import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.database import SQL_DIR, connect, initialize


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data" / "test.db"

    def test_journal_survives_restart(self):
        initialize(self.path)
        with connect(self.path) as db:
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            self.assertEqual(
                {row[0] for row in tables},
                {
                    "plants",
                    "diseases",
                    "drugs",
                    "photos",
                    "diagnoses",
                    "treatments",
                    "journal_entries",
                },
            )
            db.execute("INSERT INTO treatments(plant_id, drug_id, dosage) VALUES(1,1,'тест')")
            db.execute("INSERT INTO journal_entries(treatment_id,note) VALUES(1,'У забора')")
        initialize(self.path)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM drugs").fetchone(), (2,))
            self.assertEqual(
                db.execute("SELECT note FROM journal_entries").fetchone(), ("У забора",)
            )
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_links_and_crop(self):
        initialize(self.path)
        with connect(self.path) as db:
            db.execute("INSERT INTO plants(name_ru) VALUES('Другая культура')")
            db.execute("INSERT INTO photos(content_type,size_bytes) VALUES('image/png',100)")
            db.execute(
                "INSERT INTO diagnoses(photo_id,plant_id,result,model_version) "
                "VALUES(1,1,'Тест','stub')"
            )
            sql = (
                "INSERT INTO treatments(plant_id,diagnosis_id,drug_id,dosage) VALUES(?,?,?,'тест')"
            )
            db.execute(sql, (1, 1, 1))
            for invalid in [(2, 1, 1), (1, 99, 1), (99, None, 1), (1, None, 99)]:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql, invalid)

    def test_invalid_seed_rolls_back_schema(self):
        root = self.path.parent.parent
        (root / "schema.sql").write_bytes((SQL_DIR / "schema.sql").read_bytes())
        (root / "seed.sql").write_text("INSERT INTO missing VALUES(1);")
        with patch("app.database.SQL_DIR", root), self.assertRaises(sqlite3.OperationalError):
            initialize(self.path)
        initialize(self.path)
        with connect(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))
