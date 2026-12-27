"""Verify Docker Desktop to Windows bridge with a temporary fake pipeline and no AI checkout."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from host import server  # noqa: E402


def sample(root, workspace, data, uid):
    assert data == b"probe"
    yield {"stage": "original"}
    yield {"first": "apple_scab", "second": None}


def check():
    with tempfile.TemporaryDirectory() as temp, socket.socket() as sock:
        for name in ("experiments/lab3_pipeline.py", "experiments/sam3_crops.py", "api/server.py"):
            target = Path(temp, name)
            target.parent.mkdir(exist_ok=True)
            target.touch()
        server.workspace = Path(temp, "work")
        server.pipeline = sample
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        env = dict(
            AI_PROJECT_PATH=temp,
            QWEN_PYTHON=sys.executable,
            INFERENCE_TOKEN=secrets.token_hex(32),
            INFERENCE_MODE="host",
            INFERENCE_URL=f"http://host.docker.internal:{port}",
        )
        os.environ.update(env)
        service = uvicorn.Server(uvicorn.Config(server.app, log_level="warning"))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(50):
                if service.started:
                    break
                time.sleep(0.1)
            cmd = [
                "docker",
                "compose",
                "exec",
                "-T",
                "-e",
                "INFERENCE_MODE",
                "-e",
                "INFERENCE_URL",
                "-e",
                "INFERENCE_TOKEN",
                "api",
                "python",
                "-",
            ]
            subprocess.run(
                cmd,
                input="""import asyncio
from backend import inference
from uuid import uuid4
async def check():
    assert await inference.available()
    result=await inference.run(b'probe',str(uuid4()),'success',print)
    assert result==('apple_scab',None), result
    print('OK Docker to host')
asyncio.run(check())
""",
                text=True,
                check=True,
            )
        finally:
            service.should_exit = True
            thread.join(5)


if __name__ == "__main__":
    check()
