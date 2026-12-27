import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SQL_DIR = ROOT / "database"


@contextmanager
def connect(path):
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2):
            raise RuntimeError("Неизвестная версия SQLite")
        if version == 0:
            initial = "\n".join(
                (SQL_DIR / name).read_text(encoding="utf-8") for name in ("schema.sql", "seed.sql")
            )
            db.executescript(f"BEGIN IMMEDIATE;\n{initial}\nPRAGMA user_version=1; COMMIT;")
        if version < 2:
            sql = (ROOT / "migrations/002_prototype.sql").read_text(encoding="utf-8")
            db.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version=2; COMMIT;")


def purge(db):
    db.execute("""DELETE FROM diagnoses WHERE public_id IS NOT NULL AND state!='running'
      AND created_at<=datetime('now','-30 days')""")
    db.execute(
        "DELETE FROM photos WHERE id NOT IN (SELECT photo_id FROM diagnoses) "
        "AND uploaded_at<=datetime('now','-30 days')"
    )
    db.execute(
        "DELETE FROM sessions WHERE expires<=unixepoch() "
        "AND NOT EXISTS (SELECT 1 FROM diagnoses WHERE session=token)"
    )
