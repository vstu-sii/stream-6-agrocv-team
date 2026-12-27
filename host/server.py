import asyncio
import json
import logging
import os
import secrets
import shutil
import tempfile
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from .pipeline import pipeline

workspace = Path(tempfile.gettempdir()) / "agrocv-host"
lock = asyncio.Lock()
running = set()


async def sweep():
    while True:
        if not lock.locked():
            for folder in workspace.glob("attempt-*"):
                if (
                    folder.is_dir()
                    and not folder.is_symlink()
                    and not (getattr(folder.lstat(), "st_file_attributes", 0) & 1024)
                ):
                    shutil.rmtree(folder, ignore_errors=True)
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app):
    workspace.mkdir(exist_ok=True)
    job = asyncio.create_task(sweep())
    try:
        yield
    finally:
        job.cancel()
        with suppress(asyncio.CancelledError):
            await job
        await asyncio.gather(*running, return_exceptions=True)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def check(request):
    token = os.environ.get("INFERENCE_TOKEN", "")
    if len(token) < 32 or not secrets.compare_digest(
        request.headers.get("Authorization", "").encode(), ("Bearer " + token).encode()
    ):
        raise HTTPException(401)
    root = Path(os.environ["AI_PROJECT_PATH"]).resolve()
    if (
        not all(
            (root / name).is_file()
            for name in (
                "experiments/lab3_pipeline.py",
                "experiments/sam3_crops.py",
                "api/server.py",
            )
        )
        or not Path(os.environ["QWEN_PYTHON"]).is_file()
    ):
        raise HTTPException(503)
    return root


@app.get("/health")
async def health(request: Request):
    check(request)
    return {"busy": lock.locked()}


@app.post("/run/{uid}")
async def run(uid: UUID, request: Request):
    root = check(request)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 10 * 1024**2:
            raise HTTPException(413)
        data.extend(chunk)
    if lock.locked():
        raise HTTPException(409)
    await lock.acquire()
    queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def work():
        try:
            for event in pipeline(root, workspace, data, str(uid)):
                loop.call_soon_threadsafe(queue.put_nowait, event)
        except Exception as exc:
            logging.warning("diagnosis=%s pipeline failure %s", uid, type(exc).__name__)
        finally:
            loop.call_soon_threadsafe(lock.release)
            loop.call_soon_threadsafe(queue.put_nowait, None)

    task = asyncio.create_task(asyncio.to_thread(work))
    running.add(task)
    task.add_done_callback(running.discard)

    async def stream():
        while (item := await queue.get()) is not None:
            yield json.dumps(item) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")
