import json
import logging
import os
import shlex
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
        args,
        cwd=root,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=None if args[0] == "wsl.exe" else subprocess.DEVNULL,
    ) as command:
        try:
            return command.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(command.pid), "/T", "/F"], check=False)
            raise


def predict(root, manifest, directory, uid, counts=None):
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
    for key in ("input_tokens", "output_tokens", "visual_tokens"):
        if counts is not None and row.get(key) is not None:
            counts[key] = row[key]
    return row["prediction"]


def segment(root, folder):
    # Pass one quoted command so sourcing sam3-env.sh cannot change its arguments.
    q = shlex.quote
    directory = windows_to_linux(folder)
    python = os.getenv("SAM_PYTHON") or ".venv-sam3/bin/python"
    checkpoint = os.getenv("SAM_CHECKPOINT") or "weights/sam3.pt"
    script = (
        f"set -e; cd {q(windows_to_linux(root))}; "
        "if test -f ./sam3-env.sh; then source ./sam3-env.sh; fi; "
        f"HF_HUB_OFFLINE=1 timeout 300 {q(python)} -m experiments.sam3_crops "
        f"--checkpoint {q(checkpoint)} --manifest {q(directory + '/cases.json')} "
        f"--out {q(directory + '/crops')}"
    )
    args = ["wsl.exe", "-d", os.environ["WSL_DISTRO"], "--exec", "bash", "-c", script]
    code = call(root, args, 320)
    cases = folder / "crops" / "cases.json"
    if not cases.is_file():
        log.error("SAM3 exit=%s, missing crops/cases.json", code)
        raise RuntimeError(f"SAM3 produced no manifest (exit {code})")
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
        counts = {}
        first = predict(root, manifest, folder / "original", uid, counts)
        if counts:
            yield {"usage": counts}
        yield {"stage": "segmentation"}
        second = None
        failed_stage = None
        stage = "segmentation"
        try:
            crop = segment(root, folder)
            if crop:
                stage = "crop"
                yield {"stage": stage}
                counts = {}
                second = predict(root, crop, folder / "crop", uid, counts)
                if counts:
                    yield {"usage": counts}
        except Exception as exc:
            log.warning("diagnosis=%s stage=%s failed (%s)", uid, stage, type(exc).__name__)
            failed_stage = stage
    yield {"first": first, "second": second, "failed_stage": failed_stage}
