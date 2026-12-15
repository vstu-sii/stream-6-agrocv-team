"""Measure each explicit POST once. Keep all outcomes and never send labels or filenames to Qwen."""

import argparse
import asyncio
import hashlib
import json
import math
import time
from io import BytesIO
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from uuid import uuid4

import aiohttp

from experiments.lab3_data import image_bytes, load_cases
from ml.contract import PRIMARY


def summarize(rows, planned):
    ok = [r for r in rows if r.get("prediction") is not None]
    warm = sorted(r["http_ms"] for r in ok if r["load_ms"] == 0)
    return {
        "planned": planned,
        "recorded": len(rows),
        "successful": len(ok),
        "correct": sum(r["prediction"] == r["label"] for r in ok),
        "errors": dict(Counter(r["error"] for r in rows if r.get("error"))),
        "groups_recorded": len({r["group"] for r in rows}),
        "warm_success_n": len(warm),
        "warm_http_median_ms": median(warm) if warm else None,
        "warm_http_p95_ms": warm[math.ceil(0.95 * len(warm)) - 1] if warm else None,
    }


def trace_counts(file, attempt):
    if file is None or attempt is None:
        return {}
    for line in file:
        span = json.loads(line)
        attrs = span["attributes"]
        if span["name"] == "agrocv.analysis" and attrs.get("attempt_id") == attempt:
            return {
                k: attrs[k]
                for k in (
                    "input_tokens",
                    "visual_tokens",
                    "output_tokens",
                    "load_ms",
                    "generate_ms",
                    "processing_ms",
                )
                if k in attrs
            }
    return {}


async def measure(client, url, case, profile, repeat, traces):
    row = {
        k: case[k]
        for k in (
            "id",
            "label",
            "crop",
            "source_sha256",
            "sam3_ms",
            "sam3_load_ms",
            "sam3_checkpoint_sha256",
        )
        if k in case
    }
    row.update(
        group=case.get("group", case["id"]),
        repeat=repeat,
        profile=profile,
        request_id=None,
        attempt_id=None,
        http_status=None,
        http_ms=None,
        prediction=None,
        error=None,
        input_tokens=None,
        visual_tokens=None,
        output_tokens=None,
    )
    if case.get("sam3_error"):
        row["error"] = "SAM3:" + case["sam3_error"]
        return row
    data = image_bytes(case)
    row["sha256"] = hashlib.sha256(data).hexdigest()
    row["request_id"] = str(uuid4())
    form = aiohttp.FormData()
    for k in ("request_id", "crop", "profile"):
        form.add_field(k, row[k])
    media = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"
    form.add_field("image", BytesIO(data), filename="leaf", content_type=media)
    start = time.perf_counter()
    try:
        async with client.post(url, data=form, allow_redirects=False) as response:
            row["http_status"] = response.status
            answer = await response.json()
            row["http_ms"] = round((time.perf_counter() - start) * 1000, 3)
            row["attempt_id"] = answer.get("attempt_id")
            if response.status == 200:
                result = answer["result"]
                row.update(answer["execution"], prediction=result["disease"] or result["status"])
            else:
                row["error"] = answer["error"]["code"]
            row.update(trace_counts(traces, row["attempt_id"]))
    except (aiohttp.ClientError, TimeoutError, OSError) as exc:
        row["error"] = type(exc).__name__
        row["http_ms"] = round((time.perf_counter() - start) * 1000, 3)
    return row


async def run(args):
    cases = load_cases(args.manifest)
    if args.repeats < 1:
        raise ValueError("--repeats must be at least one")
    token = (args.run_dir / "session.token").read_text(encoding="ascii").strip()
    trace_path = args.run_dir / "traces.jsonl"
    traces = trace_path.open(encoding="utf-8") if trace_path.exists() else None
    if traces:
        traces.seek(0, 2)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.out or args.run_dir / stamp
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    planned = len(cases) * args.repeats
    try:
        async with aiohttp.ClientSession(
            headers={"Authorization": "Bearer " + token}, timeout=aiohttp.ClientTimeout(total=310)
        ) as client:
            url = f"http://127.0.0.1:{args.port}/v1/analyses"
            with (output / "requests.jsonl").open("x", encoding="utf-8") as file:
                for repeat in range(1, args.repeats + 1):
                    for case in cases:
                        row = await measure(client, url, case, args.profile, repeat, traces)
                        rows.append(row)
                        file.write(json.dumps(row, ensure_ascii=False) + "\n")
                        file.flush()
    finally:
        if traces:
            traces.close()
        (output / "summary.json").write_text(
            json.dumps(summarize(rows, planned), indent=2), encoding="utf-8"
        )
    print(output)
    return int(any(row["error"] for row in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/lab3_cases.json"))
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--run-dir", type=Path, default=Path("runs/lab3"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--profile", default=PRIMARY, choices=[PRIMARY, "qwen3-vl-2b-nf4"])
    raise SystemExit(asyncio.run(run(parser.parse_args())))
