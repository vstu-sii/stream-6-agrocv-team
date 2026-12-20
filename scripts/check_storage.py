import os
import sqlite3

with sqlite3.connect(os.environ["DATABASE_PATH"]) as db:
    assert db.execute("PRAGMA user_version").fetchone() == (2,)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.execute("""SELECT 1 FROM diagnoses d JOIN feedback f ON d.id=f.diagnosis_id
        WHERE state='completed' AND result='apple_scab' AND source='crop' AND helpful=1
        AND model_version='mock'""").fetchone()
    print("OK: final diagnosis and feedback persisted")
