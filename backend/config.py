import os
from pathlib import Path

DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "data/agrocv.db"))
MODE = os.getenv("INFERENCE_MODE", "mock")
HOST = os.getenv("INFERENCE_URL", "http://host.docker.internal:8766")
TOKEN = os.getenv("INFERENCE_TOKEN", "")
COOKIE = os.getenv("SESSION_COOKIE", "agrocv")
if MODE not in ("mock", "host") or (MODE == "host" and len(TOKEN) < 32):
    raise ValueError("Check INFERENCE_MODE and INFERENCE_TOKEN")
