"""Shared runtime rules for api/openapi.yaml v0.1.0."""

import os
import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

PRIMARY = "qwen3-vl-4b-nf4"
FALLBACK = "qwen3-vl-2b-nf4"
REVISION = "ebb281ec70b05090aa6165b016eac8ec08e71b17"
VERSION = "0.1.0"
RETRYABLE = {"GPU_OOM", "MODEL_LOAD_TIMEOUT", "INFERENCE_TIMEOUT"}
MAX_FILE = 10 * 1024**2
MAX_BODY = 11 * 1024**2
ERRORS = {
    "UNAUTHORIZED": (401, "transport", "fix_request", "Проверьте токен локальной сессии."),
    "INVALID_REQUEST": (400, "transport", "fix_request", "Проверьте поля запроса."),
    "BUSY": (409, "transport", "wait", "Уже выполняется анализ."),
    "DUPLICATE_REQUEST": (409, "transport", "fix_request", "Этот UUID уже зарегистрирован."),
    "FALLBACK_NOT_QUALIFIED": (409, "Q0", "check_local_setup", "Резервный профиль ещё не допущен."),
    "INVALID_PARENT": (409, "transport", "fix_request", "Для этого запроса резерв недоступен."),
    "INPUT_TOO_LARGE": (413, "Q1", "choose_another_image", "Превышен допустимый размер."),
    "UNSUPPORTED_MEDIA_TYPE": (
        415,
        "Q1",
        "choose_another_image",
        "Нужен JPEG или PNG в multipart/form-data.",
    ),
    "INVALID_IMAGE": (422, "Q1", "choose_another_image", "Не удалось декодировать снимок."),
    "CONTEXT_LIMIT": (422, "Q2", "choose_another_image", "Вход выходит за бюджет контекста."),
    "OUTPUT_REJECTED": (500, "Q3", "review_log", "Ответ модели не прошёл проверку."),
    "INFERENCE_FAILED": (500, "inference", "review_log", "Ошибка локальной обработки."),
    "MODEL_UNAVAILABLE": (
        503,
        "Q0",
        "check_local_setup",
        "Проверьте локальный snapshot и зависимости модели.",
    ),
    "CUDA_UNAVAILABLE": (503, "Q0", "check_local_setup", "Для модели нужна совместимая CUDA GPU."),
    "GPU_OOM": (503, "inference", "check_local_setup", "Недостаточно памяти GPU."),
    "MODEL_LOAD_TIMEOUT": (504, "Q0", "check_local_setup", "Превышено время загрузки модели."),
    "INFERENCE_TIMEOUT": (504, "inference", "review_log", "Превышено время обработки снимка."),
}


class Fault(Exception):
    def __init__(self, code, stage=None, reason=None):
        super().__init__(code)
        self.code = code
        self.status, default_stage, self.action, self.message = ERRORS[code]
        self.stage = stage or default_stage
        self.reason = reason

    def envelope(self, request_id=None, attempt_id=None, fallback=False):
        return {
            "request_id": request_id,
            "attempt_id": attempt_id,
            "error": {
                "code": self.code,
                "message": self.message,
                "stage": self.stage,
                "next_action": "offer_fallback" if fallback else self.action,
                "fallback_available": fallback,
            },
        }


@dataclass(frozen=True)
class Profile:
    profile: str
    model_id: str
    revision: str | None
    path: Path
    qualified: bool
    declared_revision: str | None = None

    def available(self):
        return bool(
            self.revision
            and self.revision in {self.path.name, self.declared_revision}
            and (self.path / "config.json").is_file()
            and any(self.path.glob("*.safetensors"))
        )

    def public(self):
        return {
            "profile": self.profile,
            "model_id": self.model_id,
            "revision": self.revision if self.available() else None,
            "qualified": self.qualified,
            "local_available": self.available(),
        }


def profiles():
    cache = Path(
        os.getenv("HF_HUB_CACHE")
        or Path(os.getenv("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"
    )
    result = {}
    for key, size in ((PRIMARY, "4B"), (FALLBACK, "2B")):
        model_id = f"Qwen/Qwen3-VL-{size}-Instruct"
        revision = REVISION if key == PRIMARY else os.getenv("AGROCV_2B_REVISION")
        if revision and not re.fullmatch("[0-9a-f]{40}", revision):
            raise ValueError(f"Invalid revision for {size}")
        default = (
            cache
            / ("models--" + model_id.replace("/", "--"))
            / "snapshots"
            / (revision or "unregistered")
        )
        path = Path(os.getenv(f"AGROCV_{size}_SNAPSHOT") or default)
        qualified = (
            key == PRIMARY
            or os.getenv("AGROCV_2B_QUALIFIED_REVISION") == revision
            and revision is not None
        )
        declared = (
            os.getenv(f"AGROCV_{size}_LOCAL_REVISION")
            if os.getenv(f"AGROCV_{size}_SNAPSHOT")
            else None
        )
        result[key] = Profile(key, model_id, revision, path, qualified, declared)
    return result


def decode_image(data):
    if len(data) > MAX_FILE:
        raise Fault("INPUT_TOO_LARGE")
    try:
        with Image.open(BytesIO(data)) as original:
            if original.format not in {"JPEG", "PNG"}:
                raise Fault("UNSUPPORTED_MEDIA_TYPE")
            if original.width * original.height > 40_000_000:
                raise Fault("INPUT_TOO_LARGE")
            original.load()
            return ImageOps.exif_transpose(original).convert("RGB")
    except Image.DecompressionBombError:
        raise Fault("INPUT_TOO_LARGE") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise Fault("INVALID_IMAGE") from None
