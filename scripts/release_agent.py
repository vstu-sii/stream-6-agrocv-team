"""Poll the trusted GHCR channel. Never execute release-provided scripts on the host."""

import argparse
import logging
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from uuid import UUID

import httpx

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "ghcr.io/vstu-sii/stream-6-agrocv-team"
SERVICES = ("api", "web")
REVISION = '{{index .Config.Labels "org.opencontainers.image.revision"}}'


def docker(*args, env=None):
    return subprocess.run(
        ["docker", *args],
        cwd=ROOT,
        env=env,
        text=True,
        check=True,
        stdout=subprocess.PIPE,
        timeout=600,
    ).stdout.strip()


def inspect(ref, field):
    return docker("image", "inspect", "-f", field, ref)


def latest():
    channel = PREFIX + "-api:main"
    docker("pull", channel)
    revision = inspect(channel, REVISION)
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Invalid release revision")
    return revision, inspect(channel, "{{.Id}}")


def download(revision, expected):
    for service in SERVICES:
        ref = f"{PREFIX}-{service}:{revision}"
        docker("pull", ref)
        if inspect(ref, REVISION) != revision or (
            service == "api" and inspect(ref, "{{.Id}}") != expected
        ):
            raise RuntimeError("Inconsistent release")
        docker("tag", ref, f"agrocv-{service}:{revision}")


def compose(stage, tag, *args):
    return docker(
        "compose",
        "-p",
        "agrocv-" + stage,
        "-f",
        "compose.dev.yml",
        "-f",
        f"compose.{stage}.yml",
        *args,
        env=dict(os.environ, AGROCV_RELEASE=tag),
    )


def deploy(stage, tag, compose=compose, photo=None):
    compose(stage, tag, "up", "-d", "--no-build", "--wait", "--wait-timeout", "120")
    for service in SERVICES:
        cid = compose(stage, tag, "ps", "-q", service)
        if docker("inspect", "-f", "{{.Image}}", cid) != inspect(
            f"agrocv-{service}:{tag}", "{{.Id}}"
        ):
            raise RuntimeError("Unexpected running image")
    addr = compose(stage, tag, "port", "web", "80")
    if not addr.startswith("127.0.0.1:"):
        raise RuntimeError("Expected local web")
    url = "http://" + addr
    if stage == "staging":
        UUID(
            subprocess.check_output(
                [sys.executable, "scripts/smoke.py", "--url", url]
                + (["--host-photo", str(photo)] if photo else []),
                cwd=ROOT,
                text=True,
                timeout=1200 if photo else 90,
            ).strip()
        )
    else:
        with httpx.Client(base_url=url, trust_env=False) as client:
            if (
                client.get("/readyz").raise_for_status().json()["mode"]
                != ("host" if photo else "mock")
                or "AgroCV" not in client.get("/").raise_for_status().text
                or not client.get("/v1/drugs").raise_for_status().json()
            ):
                raise RuntimeError("Prod smoke failed")


def current():
    # Keep immutable local references even when the previous tag was 'local'.
    ids = []
    for service in SERVICES:
        cid = compose("prod", "local", "ps", "-aq", service)
        if cid:
            ids.append(docker("inspect", "-f", "{{.Image}}", cid))
    if not ids:
        return None
    if len(ids) != 2:
        raise RuntimeError("Incomplete prod, inspect manually")
    backup = "rollback-" + "-".join(item.split(":")[-1][:12] for item in ids)
    for service, image in zip(SERVICES, ids, strict=True):
        docker("tag", image, f"agrocv-{service}:{backup}")
    return backup


def promote(tag, previous, apply=deploy):
    apply("staging", tag)
    try:
        apply("prod", tag)
    except (Exception, KeyboardInterrupt):
        if previous:
            logging.warning("Restoring %s", previous)
            apply("prod", previous)
        raise


def sync(rejected=None):
    photo = os.getenv("AGROCV_HOST_PHOTO")
    if os.getenv("INFERENCE_MODE") == "host" and not photo:
        raise ValueError("Set AGROCV_HOST_PHOTO for host deployment")
    revision, expected = latest()
    if rejected is not None and (revision, expected) in rejected:
        logging.warning("Skipping rejected build %s until a new release or restart", revision)
        return
    previous = current()
    if (
        previous
        and all(inspect(f"agrocv-{s}:{previous}", REVISION) == revision for s in SERVICES)
        and inspect(f"agrocv-api:{previous}", "{{.Id}}") == expected
    ):
        if not compose("prod", previous, "ps", "--status", "running", "-q", "api") or not compose(
            "prod", previous, "ps", "--status", "running", "-q", "web"
        ):
            deploy("prod", previous, photo=photo)
        logging.info("Already current %s", revision)
        return
    download(revision, expected)
    try:
        if photo:
            promote(revision, previous, lambda stage, tag: deploy(stage, tag, photo=photo))
        else:
            promote(revision, previous)
    except Exception:
        if rejected is not None:
            rejected.add((revision, expected))
        raise
    logging.info("Deployed %s, previous %s", revision, previous)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=300)
    args = parser.parse_args()
    if args.interval < 60:
        parser.error("Minimum interval: 60 seconds")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with socket.socket() as lock:
        lock.bind(("127.0.0.1", 18765))
        rejected = set()
        while True:
            if args.once:
                sync(rejected)
                return
            try:
                sync(rejected)
            except Exception:
                logging.exception("Release check failed")
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
