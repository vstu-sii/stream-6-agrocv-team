"""Run full-frame Qwen, release its GPU, optionally prepare SAM3 crops and repeat."""

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from api.server import local_service
from experiments.lab3 import run
from ml.contract import PRIMARY
from ml.tracing.__main__ import dashboard


def sam_interpreter(path):
    path = path.expanduser().absolute()
    if path.is_file():
        if os.name == "nt" and path.suffix.lower() != ".exe":
            raise ValueError(
                "Windows requires a Windows python.exe. Run a Linux bin/python inside WSL."
            )
        return path
    names = (
        ("Scripts/python.exe", "python.exe", "bin/python.exe")
        if os.name == "nt"
        else ("bin/python", "bin/python3")
    )
    for name in names:
        candidate = path / name
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"No SAM3 Python found at {path}. Pass sys.executable from your working SAM3 session."
    )


def sam_environment(python):
    env = os.environ.copy()
    if python.absolute() == Path(sys.executable).absolute():
        return env
    active = [
        Path(env[key]).absolute()
        for key in ("CONDA_PREFIX", "VIRTUAL_ENV")
        if env.get(key)
    ]
    paths = [
        p
        for p in os.get_exec_path(env)
        if p and not any(Path(p).absolute().is_relative_to(prefix) for prefix in active)
    ]
    for key in (
        "CONDA_PREFIX",
        "CONDA_DEFAULT_ENV",
        "VIRTUAL_ENV",
        "PYTHONHOME",
        "PYTHONPATH",
    ):
        env.pop(key, None)
    prefix = python.absolute().parent
    sam_paths = [str(prefix)]
    if os.name == "nt" and (prefix / "conda-meta").is_dir():
        env["CONDA_PREFIX"] = str(prefix)
        sam_paths.extend([str(prefix / "Library" / "bin"), str(prefix / "Scripts")])
    env["PATH"] = os.pathsep.join([*sam_paths, *paths])
    return env


async def evaluate(manifest, directory, repeats):
    async with local_service(0, directory) as port:
        status = await run(
            argparse.Namespace(
                manifest=manifest,
                repeats=repeats,
                profile=PRIMARY,
                port=port,
                run_dir=directory,
                out=directory / "metrics",
            )
        )
    dashboard(directory / "traces.jsonl", directory / "dashboard.html")
    return status


async def pipeline(args):
    if args.repeats < 1:
        raise ValueError("--repeats must be at least one")
    if args.sam_checkpoint:
        args.sam_python = sam_interpreter(args.sam_python)
        if not args.sam_checkpoint.exists():
            raise FileNotFoundError(f"No SAM3 checkpoint at {args.sam_checkpoint}")
    out = args.out or Path("runs/lab3") / datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )
    out.mkdir(parents=True, exist_ok=False)
    status = await evaluate(args.manifest, out / "full-frame", args.repeats)
    if args.sam_checkpoint:
        crops = out / "sam3-crops"
        sam = await asyncio.create_subprocess_exec(
            str(args.sam_python),
            "-m",
            "experiments.sam3_crops",
            "--checkpoint",
            str(args.sam_checkpoint),
            "--manifest",
            str(args.manifest),
            "--out",
            str(crops),
            env=sam_environment(args.sam_python),
        )
        try:
            sam_status = await sam.wait()
        finally:
            if sam.returncode is None:
                sam.kill()
                await sam.wait()
        if not (crops / "cases.json").exists():
            raise RuntimeError(
                f"SAM3 did not produce a manifest (exit {sam_status})"
            )
        paired_status = await evaluate(
            crops / "cases.json", out / "sam3-qwen", args.repeats
        )
        status = status or sam_status or paired_status
    print(out)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--manifest", type=Path, default=Path("experiments/lab3_cases.json")
    )
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--sam-checkpoint", type=Path)
    default = (
        "D:/CV_project/segmentation/materials/.venv-sam3"
        if os.name == "nt"
        else sys.executable
    )
    parser.add_argument(
        "--sam-python",
        type=Path,
        default=Path(default),
        help="SAM3 Python executable or environment directory",
    )
    raise SystemExit(asyncio.run(pipeline(parser.parse_args())))
