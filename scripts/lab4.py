"""Start the shared host lab or check all three running environments."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import httpx
from release_agent import ROOT, docker

STAGES = ("dev", "staging", "prod")


def compose(stage, *args):
    files = ["-f", "compose.dev.yml"]
    if stage != "dev":
        files.extend(["-f", f"compose.{stage}.yml"])
    project = "agrocv-lab3" if stage == "dev" else "agrocv-" + stage
    return docker("compose", "-p", project, *files, *args)


def url(stage):
    return "http://" + compose(stage, "port", "web", "80")


def check(photo):
    report = {}
    folder = ROOT / "data"
    folder.mkdir(exist_ok=True)
    for stage in STAGES:
        address = url(stage)
        print(stage, address, flush=True)
        uid = subprocess.check_output(
            [sys.executable, "scripts/smoke.py", "--url", address, "--host-photo", str(photo)],
            text=True,
            cwd=ROOT,
            timeout=1200,
        ).strip()
        compose(stage, "exec", "-T", "api", "python", "scripts/check_storage.py", uid)
        with httpx.Client(base_url=address, trust_env=False) as client:
            ops = client.get("/v1/ops").raise_for_status().json()
        row = next(r for r in ops["traces"] if r["id"] == uid)
        report[stage] = row
        print(row["state"], row["alerts"], flush=True)
        (folder / "lab4.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    for stage, row in report.items():
        ids = [r["id"] for s, r in report.items() if s != stage]
        compose(
            stage,
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            "import sqlite3,sys; db=sqlite3.connect('/data/agrocv.db'); "
            "assert not db.execute('SELECT 1 FROM diagnoses WHERE public_id IN (?,?)',"
            "sys.argv[1:]).fetchone()",
            *ids,
        )
        if row["state"] != "crop" or sum(bool(s["usage"]) for s in row["spans"]) != 2:
            raise RuntimeError(f"{stage}: incomplete double pass, see data/lab4.json")
    print("OK: 3 host diagnoses, two Qwen measurements each, separate databases")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.stop:
        for stage in reversed(STAGES):
            try:
                compose(stage, "stop")
            except subprocess.SubprocessError as exc:
                print(exc, file=sys.stderr)
        return
    if args.check:
        check(args.check.resolve(strict=True))
        return
    for stage in STAGES:
        compose(
            stage,
            "up",
            "-d",
            "--no-build" if stage == "prod" else "--build",
            "--wait",
            "--wait-timeout",
            "120",
        )
        print(stage, url(stage), flush=True)


if __name__ == "__main__":
    main()
