import asyncio
import hashlib
import io
import logging
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from PIL import Image

from . import config, inference
from .database import connect, initialize, purge
from .guards import InvalidEvent
from .limits import BudgetExceeded
from .models import LABELS, WARNINGS, Feedback, decide
from .observability import Trace, history, snapshot

LIMIT = 10 * 1024**2
tasks = set()
stages = {}


def store():
    return connect(config.DATABASE_PATH)


async def cleanup():
    while True:
        with store() as db:
            purge(db)
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app):
    history.clear()
    initialize(config.DATABASE_PATH)
    with store() as db:
        db.execute("""UPDATE sessions SET expires=unixepoch()+300 WHERE token IN
          (SELECT session FROM diagnoses WHERE state='running')""")
        db.execute("UPDATE diagnoses SET state='failed',error='INTERRUPTED' WHERE state='running'")
    timer = asyncio.create_task(cleanup())
    try:
        yield
    finally:
        timer.cancel()
        with suppress(asyncio.CancelledError):
            await timer
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(lifespan=lifespan)


@app.get("/v1/ops")
async def operations(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"mode": config.MODE, **snapshot()}


@app.get("/")
@app.get("/healthz")
def health():
    return {"status": "ok", "service": "AgroCV", "mode": config.MODE}


@app.get("/readyz")
async def ready():
    with store() as db:
        db.execute("SELECT id FROM diagnoses LIMIT 1")
    if not await inference.available():
        raise HTTPException(503, "HOST_UNAVAILABLE")
    return health()


@app.get("/v1/drugs")
def drugs():
    with store() as db:
        db.row_factory = sqlite3.Row
        return [
            dict(row) for row in db.execute("SELECT * FROM drugs WHERE is_active=1 ORDER BY name")
        ]


def key(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def active(db, token):
    return db.execute(
        """SELECT 1 FROM sessions WHERE token=? AND (expires>unixepoch()
        OR EXISTS(SELECT 1 FROM diagnoses WHERE session=token AND state='running'))""",
        (token,),
    ).fetchone()


def session(db, request):
    token = key(request.cookies.get(config.COOKIE, ""))
    if not active(db, token):
        raise HTTPException(401, "SESSION_EXPIRED")
    return token


@app.post("/v1/session")
def start(request: Request, response: Response):
    with store() as db:
        if not active(db, key(request.cookies.get(config.COOKIE, ""))):
            raw = secrets.token_urlsafe(32)
            db.execute("INSERT INTO sessions VALUES(?,unixepoch()+300)", (key(raw),))
            response.set_cookie(
                config.COOKIE,
                raw,
                httponly=True,
                samesite="strict",
                secure=request.url.scheme == "https",
            )
    return health()


async def photo(request):
    media = request.headers.get("content-type", "")
    if media not in ("image/png", "image/jpeg"):
        raise HTTPException(415, "FORMAT")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > LIMIT:
            raise HTTPException(413, "SIZE")
        data.extend(chunk)
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if (
                image.width * image.height > 40_000_000
                or image.get_format_mimetype() != media
                or getattr(image, "is_animated", False)
            ):
                raise ValueError()
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "INVALID_IMAGE") from exc
    return bytes(data), media


async def process(uid, token, data, scenario):
    start_time = time.monotonic()
    trace = Trace(uid, config.MODE)
    value = source = error = None

    def progress(stage):
        trace.stage(stage)
        stages[uid] = stage
        logging.getLogger("uvicorn.error").info("diagnosis=%s stage=%s", uid, stage)

    try:
        async with asyncio.timeout(1100):
            value, source = decide(*await inference.run(data, uid, scenario, progress, trace))
    except (Exception, asyncio.CancelledError) as exc:
        error = "INFERENCE_FAILED"
        if isinstance(exc, BudgetExceeded):
            trace.alert("TOKEN_LIMIT")
        elif isinstance(exc, InvalidEvent):
            trace.alert("HOST_CONTRACT")
        logging.warning("diagnosis=%s failed at %s (%s)", uid, stages.get(uid), type(exc).__name__)
    finally:
        ms = int(1000 * (time.monotonic() - start_time))
        trace.finish(ms, source, error)
        with store() as db:
            db.execute(
                """UPDATE diagnoses SET state=?,result=?,source=?,error=?,duration_ms=?,
                disease_id=CASE WHEN ?='apple_scab' THEN 1 END WHERE public_id=?""",
                ("failed" if error else "completed", value or "", source, error, ms, value, uid),
            )
            db.execute("UPDATE sessions SET expires=unixepoch()+300 WHERE token=?", (token,))
        stages.pop(uid, None)


@app.post("/v1/diagnoses", status_code=202)
async def submit(request: Request, request_id: UUID, scenario: str = "success"):
    if scenario not in inference.SCENARIOS or (config.MODE == "host" and scenario != "success"):
        raise HTTPException(400, "SCENARIO")
    with store() as db:
        session(db, request)
    data, media = await photo(request)
    uid = str(uuid4())
    with store() as db:
        db.execute("BEGIN IMMEDIATE")
        token = session(db, request)
        old = db.execute(
            "SELECT public_id FROM diagnoses WHERE session=? AND request_id=?",
            (token, str(request_id)),
        ).fetchone()
        if old:
            return {"id": old[0]}
        if db.execute("SELECT 1 FROM diagnoses WHERE state='running'").fetchone():
            raise HTTPException(409, "BUSY")
        pid = db.execute(
            "INSERT INTO photos(content_type,size_bytes) VALUES(?,?)", (media, len(data))
        ).lastrowid
        db.execute(
            """INSERT INTO diagnoses(photo_id,plant_id,result,model_version,session,
           request_id,public_id,state,prompt_version) VALUES(?,1,'',?,?,?,?,'running',?)""",
            (
                pid,
                "mock" if config.MODE == "mock" else "qwen3-vl-4b-nf4",
                token,
                str(request_id),
                uid,
                "mock" if config.MODE == "mock" else "observations_first-lab1",
            ),
        )
    stages[uid] = "pending"
    task = asyncio.create_task(process(uid, token, data, scenario))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return {"id": uid}


def lookup(db, uid, request):
    token = session(db, request)
    db.row_factory = sqlite3.Row
    row = db.execute(
        "SELECT * FROM diagnoses WHERE public_id=? AND session=?", (str(uid), token)
    ).fetchone()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row


@app.get("/v1/diagnoses/{uid}")
async def status(uid: UUID, request: Request):
    with store() as db:
        row = lookup(db, uid, request)
        return {
            "state": row["state"],
            "stage": stages.get(str(uid)),
            "result": LABELS.get(row["result"]),
            "source": row["source"],
            "warning": WARNINGS.get(row["source"]),
            "error": row["error"],
            "duration_ms": row["duration_ms"],
            "mode": row["model_version"],
        }


@app.post("/v1/diagnoses/{uid}/feedback")
def feedback(uid: UUID, body: Feedback, request: Request):
    with store() as db:
        row = lookup(db, uid, request)
        if row["state"] != "completed":
            raise HTTPException(409, "NO_RESULT")
        db.execute("INSERT OR REPLACE INTO feedback VALUES(?,?)", (row["id"], body.helpful))
    return {"saved": True}
