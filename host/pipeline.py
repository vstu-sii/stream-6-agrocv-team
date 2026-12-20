import json
import logging
import os
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger("uvicorn.error")


def windows_to_linux(path):
    resolved = path.resolve()
    return (
        "/mnt/" + resolved.drive[0].lower() + "/" + resolved.relative_to(resolved.anchor).as_posix()
    )


def call(root, args, timeout):
    env = os.environ.copy()
    env.pop("INFERENCE_TOKEN", None)
    env["HF_HUB_OFFLINE"] = "1"
    with subprocess.Popen(
        args, cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ) as command:
        try:
            return command.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(command.pid), "/T", "/F"], check=False)
            raise


def predict(root, manifest, directory, uid):
    result = call(
        root,
        [
            os.environ["QWEN_PYTHON"],
            "-m",
            "experiments.lab3_pipeline",
            "--manifest",
            str(manifest),
            "--out",
            str(directory),
            "--repeats",
            "1",
        ],
        360,
    )
    if result:
        raise RuntimeError("Qwen failed")
    metrics = directory / "full-frame" / "metrics" / "requests.jsonl"
    row = json.loads(metrics.read_text(encoding="utf-8"))
    if row["error"] or not row["prediction"]:
        raise RuntimeError("Invalid Qwen result")
    safe = {
        key: row.get(key)
        for key in (
            "request_id",
            "attempt_id",
            "http_ms",
            "input_tokens",
            "output_tokens",
            "profile",
        )
    }
    log.info("diagnosis=%s stage=%s trace=%s", uid, directory.name, json.dumps(safe))
    return row["prediction"]


def segment(root, folder):
    # Bash получает пути как позиционные аргументы, без подстановки в код.
    script = """set -e
cd "$1"
if test -f ./sam3-env.sh; then source ./sam3-env.sh; fi
HF_HUB_OFFLINE=1 timeout 300 "$2" -m experiments.sam3_crops --checkpoint "$3" \\
--manifest "$4/cases.json" --out "$4/crops"
"""
    code = call(
        root,
        [
            "wsl.exe",
            "-d",
            os.environ["WSL_DISTRO"],
            "--",
            "bash",
            "-c",
            script,
            "agrocv",
            windows_to_linux(root),
            os.getenv("SAM_PYTHON", ".venv-sam3/bin/python"),
            os.getenv("SAM_CHECKPOINT", "weights/sam3.pt"),
            windows_to_linux(folder),
        ],
        320,
    )
    cases = folder / "crops" / "cases.json"
    (row,) = json.loads(cases.read_text(encoding="utf-8"))
    if code == 1 and row.get("sam3_error") == "no_leaf":
        return None
    if code or "sam3_error" in row or not row.get("image"):
        raise RuntimeError("SAM3 failed")
    return cases


def pipeline(root, workspace, data, uid):
    with tempfile.TemporaryDirectory(dir=workspace, prefix="attempt-") as directory:
        folder = Path(directory)
        (folder / "leaf").write_bytes(data)
        manifest = folder / "cases.json"
        # AI loader requires a reference label. It is not sent to Qwen or used as ground truth.
        manifest.write_text(
            json.dumps(
                [{"id": uid, "image": "leaf", "crop": "apple", "label": "other_or_unknown"}]
            ),
            encoding="utf-8",
        )
        yield {"stage": "original"}
        first = predict(root, manifest, folder / "original", uid)
        yield {"stage": "segmentation"}
        crop = segment(root, folder)
        second = None
        if crop:
            yield {"stage": "crop"}
            second = predict(root, crop, folder / "crop", uid)
    yield {"first": first, "second": second}
