import collections
import hashlib
import json
import statistics
from pathlib import Path

here = Path(__file__).resolve().parent
p = here.parents[1] / Path("docs/quality/golden-dataset/cases.jsonl")
d = json.load(open(here / "result/results.json", encoding="utf-8"))
a = list(map(json.loads, open(here / "result/answers.jsonl", encoding="utf-8")))
assert (
    a == d["rows"]
    and len(a) == 40
    and hashlib.sha256(p.read_bytes()).hexdigest() == d["cases_sha256"]
)
for r, c in zip(a, map(json.loads, p.read_text(encoding="utf-8").splitlines()), strict=True):
    e = c["expected"]
    assert (r["id"], r["uc"], r["target"]) == (
        c["id"],
        c["use_case_id"],
        e["class_id"] or e["reason"],
    )
    if r.get("http") == 200:
        v = json.loads(r["raw_answer"])
        assert v == r["response"]["result"]
        t = v["disease"] or v["status"]
        if t == "no_visible_symptoms":
            t = "healthy"
        assert t == r["prediction"] and r["passed"] == (
            t
            == {"image_quality": "insufficient_image", "out_of_scope": "other_or_unknown"}.get(
                r["target"], r["target"]
            )
        )
        assert r["execution"]["model_revision"] == d["revision"]
    elif r["uc"] == "UC-05":
        assert (r["http"], r["response"]["error"]["code"]) == {
            "invalid_file": (422, "INVALID_IMAGE"),
            "unsupported_media_type": (415, "UNSUPPORTED_MEDIA_TYPE"),
            "file_too_large": (413, "INPUT_TOO_LARGE"),
        }[r["target"]] and "result" not in r["response"]
    else:
        assert c["harness"]["fault"] and r["passed"] is None
x = a[:24]
y = a[:32]
f = []
for k in sorted(set(r["target"] for r in x)):
    m = collections.Counter(r["prediction"] for r in x if r["target"] == k)
    f.append(2 * m[k] / (sum(m.values()) + sum(r["prediction"] == k for r in x)))
    print(k, m, f[-1])
times = sorted(r["ms"] for r in y)
assert statistics.mean(f) == d["macro_f1"] and sum(r["passed"] for r in x) / 24 == d["accuracy"]
print(
    statistics.mean(f),
    statistics.median(times),
    times[-2:],
    sum(times),
    sum(r["input_tokens"] for r in y),
    sum(r["output_tokens"] for r in y),
)
assert len(y) == 32 and sum(r["passed"] is True for r in a) == 18
assert sum(r["passed"] is False for r in a) == 18
assert sum(r["passed"] is None for r in a) == 4
print("OK: 40 записей проверены. Accuracy =", d["accuracy"])
