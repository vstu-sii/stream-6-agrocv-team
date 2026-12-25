"""Стенд Delivery. Модель заменена демонстрационным ответом."""

import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

from app.config import APP_NAME, APP_STAGE, DATABASE_PATH
from app.database import connect, initialize


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize(DATABASE_PATH)
    yield


app = FastAPI(title="AgroCV API", version="0.1.0", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    try:
        if not DATABASE_PATH.is_file():
            raise HTTPException(503, "Файл базы данных недоступен")
        with connect(DATABASE_PATH) as db:
            db.execute("SELECT id FROM drugs LIMIT 1")
    except sqlite3.Error as exc:
        raise HTTPException(503, "Хранилище недоступно") from exc
    return {"status": "ok"}


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": APP_NAME,
        "version": app.version,
        "stage": APP_STAGE,
        "status": "ok",
        "model": "stub",
        "database": "sqlite",
    }


@app.get("/v1/drugs")
def drugs() -> list[dict]:
    """Демонстрационные записи из локального справочника."""
    with connect(DATABASE_PATH) as db:
        db.row_factory = sqlite3.Row
        return [
            dict(row) for row in db.execute("SELECT * FROM drugs WHERE is_active = 1 ORDER BY id")
        ]


@app.post("/v1/diagnose")
def diagnose(busy: bool = False) -> dict:
    """Заглушка ЛР 2. Параметр busy имитирует занятость модели."""
    if busy:
        raise HTTPException(409, detail={"code": "BUSY", "message": "Повторите запрос вручную"})
    return {"stub": True, "message": "Демонстрация. Изображение не анализировалось."}
