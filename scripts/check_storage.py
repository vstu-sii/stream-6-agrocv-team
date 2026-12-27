"""Check the exact attempt returned by smoke.py, including its feedback."""

import argparse
import os
import sqlite3
from uuid import UUID

parser = argparse.ArgumentParser()
parser.add_argument("diagnosis", type=UUID)
args = parser.parse_args()
mode = os.getenv("INFERENCE_MODE", "mock")
with sqlite3.connect(os.environ["DATABASE_PATH"]) as db:
    assert db.execute("PRAGMA user_version").fetchone() == (2,)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    row = db.execute(
        """SELECT model_version,result,source,duration_ms FROM diagnoses d
        JOIN feedback f ON d.id=f.diagnosis_id
        WHERE public_id=? AND state='completed' AND helpful=1 AND error IS NULL""",
        (str(args.diagnosis),),
    ).fetchone()
    assert row and row[1] and row[3] is not None, "Missing completed attempt or feedback"
    if mode == "mock":
        assert row[:3] == ("mock", "apple_scab", "crop"), row
    else:
        assert row[0] == "qwen3-vl-4b-nf4", row
    print("OK", args.diagnosis, mode, row)
