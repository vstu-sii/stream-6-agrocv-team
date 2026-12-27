"""Run an isolated Compose release rehearsal. Only disposable mock projects are touched."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid4

from release_agent import deploy, promote

ROOT = Path(__file__).resolve().parents[1]


def run(*args, **kwargs):
    return subprocess.run(args, cwd=ROOT, text=True, check=True, **kwargs)


def output(*args, **kwargs):
    return run(*args, stdout=subprocess.PIPE, **kwargs).stdout.strip()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollback", action="store_true", help="Also simulate a failed deployment")
    rollback = parser.parse_args().rollback
    release = "check-" + uuid4().hex[:12]
    broken = release + "-bad"
    projects = ["staging", "prod"]
    env = dict(os.environ, AGROCV_RELEASE=release, INFERENCE_MODE="mock", INFERENCE_TOKEN="")
    for stage in projects:
        for service in ("API", "WEB"):
            env[f"{stage.upper()}_{service}_PORT"] = "0"

    def compose(stage, *args, tag=release):
        return output(
            "docker",
            "compose",
            "-p",
            f"agrocv-{release}-{stage}",
            "-f",
            "compose.dev.yml",
            "-f",
            f"compose.{stage}.yml",
            *args,
            env=dict(env, AGROCV_RELEASE=tag),
        )

    def start(stage, tag=release):
        compose(stage, "up", "-d", "--no-build", "--wait", "--wait-timeout", "90", tag=tag)

    def verify_image(stage, service):
        cid = compose(stage, "ps", "-q", service)
        actual = output("docker", "inspect", "-f", "{{.Image}}", cid)
        expected = output(
            "docker", "image", "inspect", "-f", "{{.Id}}", f"agrocv-{service}:{release}"
        )
        require(actual == expected, f"Unexpected image for {stage}/{service}")
        return actual

    def smoke(stage):
        addr = compose(stage, "port", "web", "80")
        require(addr.startswith("127.0.0.1:"), "Expected loopback binding")
        return str(UUID(output(sys.executable, "scripts/smoke.py", "--url", "http://" + addr)))

    def check_data(stage):
        other = "prod" if stage == "staging" else "staging"
        compose(stage, "exec", "-T", "api", "python", "scripts/check_storage.py", ids[stage])
        count = compose(
            stage,
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            "import sqlite3,sys; print(sqlite3.connect('/data/agrocv.db').execute("
            "'SELECT count(*) FROM diagnoses WHERE public_id=?',(sys.argv[1],)).fetchone()[0])",
            ids[other],
        )
        require(count == "0", "Cross-environment data leak")

    configs = [json.loads(compose(s, "config", "--format", "json")) for s in projects]
    cookies = [cfg["services"]["api"]["environment"].pop("SESSION_COOKIE") for cfg in configs]
    require(len(set(cookies)) == 2, "Shared session cookie")
    require(configs[0]["services"] == configs[1]["services"], "Different services")
    volumes = [c["volumes"]["db-data"]["name"] for c in configs]
    require(len(set(volumes)) == 2, "Shared database")
    for stage, volume in zip(projects, volumes, strict=True):
        require(volume == f"agrocv-{release}-{stage}_db-data", "Unexpected volume name")
    try:
        compose("staging", "build")
        images = {}
        ids = {}
        for stage in projects:
            start(stage)
            images[stage] = {s: verify_image(stage, s) for s in ("api", "web")}
            ids[stage] = smoke(stage)
        for stage in projects:
            check_data(stage)

        report = dict(mode="mock", images=images, isolated=True, diagnoses=ids)
        if not rollback:
            print(json.dumps(report))
            return

        # Only the disposable API image fails. The application source stays intact.
        run(
            "docker",
            "build",
            "-t",
            f"agrocv-api:{broken}",
            "-",
            input=f'FROM agrocv-api:{release}\nCMD ["python", "-c", "raise SystemExit(42)"]\n',
        )
        run("docker", "tag", f"agrocv-web:{release}", f"agrocv-web:{broken}")
        # Inject the fault only after a healthy staging deployment.
        restored = []

        def apply(stage, tag):
            actual = broken if stage == "prod" and tag == "candidate" else release

            def isolated(stage, revision, *args):
                return compose(stage, *args, tag=revision)

            try:
                deploy(stage, actual, isolated)
            except subprocess.CalledProcessError:
                cid = compose("prod", "ps", "-aq", "api", tag=broken)
                code = output("docker", "inspect", "-f", "{{.State.ExitCode}}", cid)
                require(code == "42", "Unexpected deployment failure")
                raise
            if stage == "prod" and tag == release:
                restored.append(tag)

        try:
            promote("candidate", release, apply)
        except subprocess.CalledProcessError:
            require(restored == [release], "Rollback failed")
        else:
            raise RuntimeError("Bad release was accepted")
        for stage in projects:
            for service in ("api", "web"):
                verify_image(stage, service)
            check_data(stage)
        report.update(rollback_exit=42, after_rollback=smoke("prod"))
        print(json.dumps(report))
    finally:
        for stage in projects:
            compose(stage, "down", "-v")
        for service in ("web", "api"):
            for tag in (broken, release) if rollback else (release,):
                subprocess.run(
                    ["docker", "image", "rm", f"agrocv-{service}:{tag}"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                )


if __name__ == "__main__":
    main()
