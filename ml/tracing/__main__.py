"""Render a self-contained local dashboard from OpenTelemetry JSONL."""

import argparse
import html
import json
from pathlib import Path


def dashboard(source, output):
    panels = []
    with source.open(encoding="utf-8") as spans:
        for line in spans:
            span = json.loads(line)
            if span["name"] != "agrocv.analysis":
                continue
            data = span["attributes"]
            status = span["status"].get("description") or span["status"]["status_code"]
            summary = " · ".join(
                str(x) for x in (span["start_time"], data["crop"], status, data["request_id"])
            )
            details = []
            for key, label in (("prompt", "Промпт"), ("raw_answer", "Ответ Qwen")):
                details.append(f"<h3>{label}</h3><pre>{html.escape(data.get(key, '—'))}</pre>")
            metrics = {k: v for k, v in data.items() if k not in {"prompt", "raw_answer"}}
            details.append(
                "<h3>Параметры и метрики</h3><pre>"
                + html.escape(json.dumps(metrics, ensure_ascii=False, indent=2))
                + "</pre>"
            )
            panels.append(
                "<details><summary>"
                + html.escape(summary)
                + "</summary>"
                + "".join(details)
                + "</details>"
            )
    output.write_text(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Трейсы AgroCV</title>'
        "<style>body{font:16px system-ui;max-width:70rem;margin:3rem auto;padding:0 1rem}"
        "summary{cursor:pointer;padding:1rem 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;"
        "background:#f1f5f2;padding:1rem}</style><h1>Трейсы AgroCV</h1>"
        + "".join(reversed(panels))
        + "</html>",
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("runs/lab3/traces.jsonl"))
    parser.add_argument("--output", type=Path, default=Path("runs/lab3/dashboard.html"))
    args = parser.parse_args()
    dashboard(args.source, args.output)
