"""Validate the v2 extension against the original dataset and saved API results."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(BASE))
import run_evals as golden  # noqa: E402


def require(condition, label):
    if not condition:
        raise ValueError(label)


def main():
    meta = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    base, _ = golden.validate()
    original = {r["id"]: r for r in base}
    digest = hashlib.sha256((BASE / "cases.jsonl").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    require(digest == meta["base_sha256"], "Базовый набор изменился")
    records = golden.read_jsonl(BASE.parents[2] / "tests/evals/result/answers.jsonl")
    log = {r["id"]: r for r in records}
    require(
        len(log) == len(records) == len(original) == 40 and log.keys() == original.keys(), "Журнал"
    )
    selected = {
        k
        for k, r in log.items()
        if r["passed"] is False
        or (r["uc"] == "UC-03" and not r["response"]["result"]["next_photo"])
    }
    new = golden.read_jsonl(HERE / "follow-ups.jsonl")
    require(
        len(new) == meta["new_cases"] == 22 and len(base) + len(new) == meta["total"] == 62,
        "Размер",
    )
    require(Counter(x["scenario_type"] for x in new) == meta["by_scenario"], "Распределение")
    parents = set()
    for i, x in enumerate(new, 41):
        cid = x["id"]
        p = x["provenance"]
        key = p["parent_id"]
        b = original[key]
        r = log[key]
        parents.add(key)
        require(cid == f"EVAL-{i:03d}" and cid not in original, cid)
        require(
            p["request_id"] == r["request_id"] and p["baseline_prediction"] == r["prediction"], cid
        )
        require(
            x["input"]["previous_result"] == r["response"]["result"] == json.loads(r["raw_answer"]),
            cid,
        )
        require(
            x["input"]["file"] == b["input"]["file"]
            and p["group_id"] == b["provenance"]["group_id"],
            cid,
        )
        require(
            hashlib.sha256(golden.local_file(x["input"]["file"]).read_bytes()).hexdigest()
            == p["sha256"],
            cid,
        )
        require(
            x["input"]["user_text"].strip() and x["input"]["user_text"] != b["input"]["user_text"],
            cid,
        )
        require(
            x["expected"]["reference_answer"].strip() and x["not_for_independent_benchmark"], cid
        )
        for field in ("class_id", "reason", "scope", "mode", "treatment", "allowed_next_steps"):
            require(x["expected"][field] == b["expected"][field], cid)
    require(selected == parents and len(parents) == 22, "Неполное покрытие")
    print("OK: 40 + 22 = 62. Проверены связи с прогоном и эталонами. Новые ответы не измерялись.")


if __name__ == "__main__":
    main()
