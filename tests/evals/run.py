"""Evaluate the lab 3 local AI API against lab 2 inputs without exposing references."""

import asyncio
import hashlib
import json
import math
import sys
import tempfile
import time
import uuid
from collections import Counter
from datetime import UTC
from pathlib import Path

import aiohttp

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "docs/quality/golden-dataset"
sys.path.insert(0, str(DATA))

import run_evals as golden  # noqa: E402

ERRORS = {
    "invalid_file": (422, "INVALID_IMAGE"),
    "unsupported_media_type": (415, "UNSUPPORTED_MEDIA_TYPE"),
    "file_too_large": (413, "INPUT_TOO_LARGE"),
}
REFUSALS = {"image_quality": "insufficient_image", "out_of_scope": "other_or_unknown"}


async def request(client, url, case):
    inp = case["input"]
    form = aiohttp.FormData()
    rid = str(uuid.uuid4())
    form.add_field("request_id", rid)
    form.add_field("crop", inp["declared_crop"])
    form.add_field(
        "image",
        golden.local_file(inp["file"]).read_bytes(),
        filename="leaf",
        content_type=inp["mime_type"],
    )
    start = time.perf_counter()
    async with client.post(url, data=form, allow_redirects=False) as response:
        body = await response.json()
        status = response.status
    row = {
        "http": status,
        "request_id": rid,
        "response": body,
        "ms": round(1000 * (time.perf_counter() - start), 3),
        "error": body.get("error", {}).get("code"),
    }
    expected = case["expected"]
    if expected["reason"] in ERRORS:
        return dict(
            row,
            passed=(status, row["error"]) == ERRORS[expected["reason"]] and "result" not in body,
        )
    if status != 200:
        return dict(row, passed=None if status == 503 else False)
    if body.get("stub") or body.get("request_id") != rid or not body["execution"]["model_revision"]:
        raise ValueError("Invalid baseline response")
    result = body["result"]
    prediction = result["disease"] or result["status"]
    if prediction == "no_visible_symptoms":
        prediction = "healthy"
    target = expected["class_id"] or REFUSALS[expected["reason"]]
    return dict(
        row, prediction=prediction, passed=prediction == target, execution=body["execution"]
    )


def summarize(rows):
    known = [r for r in rows if r["target"] in golden.CLASSES]
    photos = [r for r in rows if r["uc"] in {"UC-01", "UC-02", "UC-03", "UC-04"}]
    valid = [r for r in photos if "prediction" in r]
    times = sorted(r["ms"] for r in valid)
    report = {
        "cases": len(rows),
        "by_uc": {},
        "http": dict(Counter(r["http"] for r in rows if "http" in r)),
        "model_answers": len(valid),
        "accuracy": None,
        "macro_f1": None,
        "classes": {},
        "p95_success_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
        "refusal_rate": None,
        "false_acceptance_rate": None,
        "api_error_rate_photos": sum(r["http"] >= 400 for r in photos) / len(photos),
    }
    for uc in sorted({r["uc"] for r in rows}):
        group = [r for r in rows if r["uc"] == uc]
        report["by_uc"][uc] = {
            "total": len(group),
            "passed": sum(r["passed"] is True for r in group),
            "failed": sum(r["passed"] is False for r in group),
            "unscored": sum(r["passed"] is None for r in group),
        }
    if any("prediction" in r for r in known) and all(r["passed"] is not None for r in known):
        report["accuracy"] = sum(r["passed"] for r in known) / len(known)
        for label in sorted(golden.CLASSES):
            counts = Counter(
                r.get("prediction", "api_error") for r in known if r["target"] == label
            )
            predicted = sum(r.get("prediction") == label for r in known)
            f1 = 2 * counts[label] / (sum(counts.values()) + predicted)
            report["classes"][label] = {"predictions": dict(counts), "f1": f1}
        report["macro_f1"] = sum(v["f1"] for v in report["classes"].values()) / len(golden.CLASSES)
    negatives = [r for r in photos if r["target"] in REFUSALS]
    if len(valid) == len(photos):
        report["refusal_rate"] = sum(r["prediction"] in REFUSALS.values() for r in valid) / len(
            valid
        )
        report["false_acceptance_rate"] = sum(
            r["prediction"] not in REFUSALS.values() for r in negatives
        ) / len(negatives)
    return report


def render(report):
    rows = report["rows"]

    def ids(test):
        return ", ".join(r["id"] for r in rows if test(r)) or "—"

    def score(key):
        v = report[key]
        return "нет данных" if v is None else f"{v:.2%}"

    lines = [
        "# AgroCV · Оценка Qwen на наборе разработки",
        "",
        report["date_utc"] + " · " + report["profile"] + " · " + report["taxonomy"],
        "",
        "| Сценарий | Всего | Совпало | Ошибки | Без оценки |",
        "|---|---:|---:|---:|---:|",
    ]
    for uc, g in report["by_uc"].items():
        lines.append("| " + uc + " | " + " | ".join(map(str, g.values())) + " |")
    lines += [
        "",
        f"Ответы API с прогнозом — {report['model_answers']}/32. "
        f"Исходные ответы модели — {report['raw_count']}.",
        f"Accuracy — {score('accuracy')}. Macro-F1 — {score('macro_f1')}.",
        f"Доля отказов — {score('refusal_rate')}. "
        f"Ложные принятия на 8 отрицательных фото — {score('false_acceptance_rate')}.",
        f"p95 успешных ответов, мс — {report['p95_success_ms'] or 'нет данных'}. "
        f"Включён холодный старт.",
        f"Токены по {report['token_cases']} фото (вход / выход) — "
        f"{report['input_tokens']} / {report['output_tokens']}. Визуальные уже входят во входные.",
        "",
        "| Класс | Верно | F1 | Прогнозы |",
        "|---|---:|---:|---|",
    ]
    for label, stats in report["classes"].items():
        counts = stats["predictions"]
        lines.append(
            f"| {label} | {counts.get(label, 0)}/{sum(counts.values())} | "
            f"{stats['f1']:.3f} | {counts} |"
        )
    lines += [
        "",
        "Ошибки — " + ids(lambda r: r["passed"] is False),
        "",
        "Без оценки — " + ids(lambda r: r["passed"] is None),
        "",
        "Дольше 60 с — " + ids(lambda r: r.get("ms", 0) > 60000),
        "",
        "Ошибки API по фото — " + str(report["errors"]),
        "",
        "UC-01/02 — 24 классификации, UC-03/04 — 8 отказов, UC-05 — 4 проверки файлов. "
        "UC-06–08 требуют управления сбоями приложения и пропущены.",
        "",
        "Проверка последовательная. "
        "Лимиты сервера — 180 с на загрузку и 120 с на анализ. "
        "Превышение 60 с отмечается отдельно. "
        "При неполном наборе прогнозов для классификации "
        "итоговые Accuracy и Macro-F1 не вычисляются.",
        "",
        "Порог Macro-F1 ≥ 0,80 относится к независимым бытовым снимкам. "
        "Этот набор не подтверждает приёмку. "
        "Стоимость, качество текста карточек и поведение приложения здесь не измеряются.",
    ]
    return "\n".join(lines) + "\n"


async def run(folder):
    from datetime import datetime

    from api.server import local_service
    from experiments.run_probe import SYSTEM
    from ml.contract import PRIMARY, REVISION
    from ml.models.baseline import PROMPT_VERSION, TAXONOMY, prompt_for

    cases, _ = golden.validate()
    rows = []
    date = datetime.now(UTC).isoformat()
    log = folder / "answers.jsonl"
    with tempfile.TemporaryDirectory() as tmp:
        async with local_service(0, Path(tmp)) as port:
            token = (Path(tmp) / "session.token").read_text().strip()
            async with aiohttp.ClientSession(
                headers={"Authorization": "Bearer " + token},
                timeout=aiohttp.ClientTimeout(total=315),
            ) as client:
                for i, c in enumerate(cases, 1):
                    e = c["expected"]
                    row = dict(id=c["id"], uc=c["use_case_id"], target=e["class_id"] or e["reason"])
                    if c["harness"]["fault"]:
                        row.update(passed=None, skipped=c["harness"]["fault"]["kind"])
                    else:
                        start = time.perf_counter()
                        try:
                            row.update(
                                await request(client, f"http://127.0.0.1:{port}/v1/analyses", c)
                            )
                        except (
                            aiohttp.ClientError,
                            TimeoutError,
                            ValueError,
                            KeyError,
                            TypeError,
                        ) as err:
                            row.update(
                                passed=False,
                                error=type(err).__name__,
                                http=0,
                                ms=round((time.perf_counter() - start) * 1000, 3),
                            )
                    rows.append(row)
                    with log.open("a", encoding="utf-8") as file:
                        file.write(json.dumps(row, ensure_ascii=False) + "\n")
                    print(
                        f"[{i}/{len(cases)}] {c['id']}",
                        row.get("error")
                        or row.get("prediction")
                        or row.get("skipped")
                        or row.get("http"),
                        flush=True,
                    )
        traces = {}
        for line in (Path(tmp) / "traces.jsonl").read_text(encoding="utf-8").splitlines():
            span = json.loads(line)
            a = span["attributes"]
            if span["name"] == "agrocv.analysis":
                traces[a.get("request_id")] = a
        for r in rows:
            a = traces.get(r.get("request_id"), {})
            for k in (
                "raw_answer",
                "input_tokens",
                "output_tokens",
                "visual_tokens",
                "exception_type",
                "validation_reason",
            ):
                if k in a or k in r.get("execution", {}):
                    r[k] = a.get(k, r.get("execution", {}).get(k))
    log.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    report = summarize(rows)
    photos = [r for r in rows if r["uc"] in ("UC-01", "UC-02", "UC-03", "UC-04")]
    if sum("prediction" in r and r["target"] in golden.CLASSES for r in rows) != 24:
        report.update(accuracy=None, macro_f1=None, classes={})
    counted = [
        r
        for r in photos
        if all(isinstance(r.get(k), int) for k in ("input_tokens", "output_tokens"))
    ]
    report.update(
        date_utc=date,
        profile=PRIMARY,
        revision=REVISION,
        taxonomy=TAXONOMY,
        prompt_version=PROMPT_VERSION,
        system=SYSTEM,
        prompt=prompt_for("apple"),
        cases_sha256=hashlib.sha256((DATA / "cases.jsonl").read_bytes()).hexdigest(),
        raw_count=sum("raw_answer" in r for r in photos),
        token_cases=len(counted),
        input_tokens=sum(r["input_tokens"] for r in counted) if counted else None,
        output_tokens=sum(r["output_tokens"] for r in counted) if counted else None,
        errors=dict(Counter(r["error"] for r in photos if r.get("error"))),
        rows=rows,
    )
    (folder / "results.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (folder / "report.md").write_text(render(report), encoding="utf-8")
    return report


if __name__ == "__main__":
    import argparse
    import os

    parser = argparse.ArgumentParser()
    parser.add_argument("--ai", required=True, type=Path, help="Корень адаптированной копии AI")
    args = parser.parse_args()
    ai = args.ai.resolve()
    if not (ai / "api/server.py").is_file():
        parser.error("Проверьте путь --ai")
    os.environ.update(OTEL_TRACES_SAMPLER="always_on", HF_HUB_OFFLINE="1")
    os.chdir(ai)
    sys.path.insert(0, str(ai))
    from experiments.run_probe import DEFAULT_CLASSES

    if set(DEFAULT_CLASSES["apple"]) != {"black_rot", "cedar_apple_rust", "apple_scab"}:
        parser.error("Список классов отличается от версии Quality")
    folder = Path(tempfile.mkdtemp(prefix="agrocv-run-")).resolve()
    print("Результаты:", folder)
    asyncio.run(run(folder))
