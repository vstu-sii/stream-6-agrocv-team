"""Локальное хранилище AgroCV. Единственный владелец файла — API."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parents[1] / "database"


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
    finally:
        db.close()


def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        # В режиме sqlite3 по умолчанию executescript завершает прежнюю транзакцию.
        # Открываем транзакцию внутри скрипта. При ошибке connect откатит оба файла.
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            schema = (SQL_DIR / "schema.sql").read_text(encoding="utf-8")
            seed = (SQL_DIR / "seed.sql").read_text(encoding="utf-8")
            db.executescript(f"BEGIN IMMEDIATE;\n{schema}\n{seed}\nPRAGMA user_version = 1;")
        elif version != 1:
            raise RuntimeError(f"Неизвестная версия схемы SQLite: {version}")
        db.execute("SELECT id FROM drugs LIMIT 1")
