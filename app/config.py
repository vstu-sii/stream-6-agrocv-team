"""Настройки API из окружения."""

import os
from pathlib import Path

APP_NAME = os.getenv("APP_NAME", "agrocv-api")
APP_STAGE = os.getenv("APP_STAGE", "dev")
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "data/agrocv.db"))
