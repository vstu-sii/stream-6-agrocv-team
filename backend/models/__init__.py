from pydantic import BaseModel, StrictBool


class Feedback(BaseModel):
    model_config = {"extra": "forbid"}
    helpful: StrictBool


LABELS = {
    "apple_scab": "Возможна парша яблони",
    "apple_rust": "Возможна ржавчина яблони",
    "no_visible_symptoms": "На листе не видно явных признаков болезни",
    "insufficient_image": "Недостаточно данных для оценки",
    "other_or_unknown": "Не удалось определить состояние листа",
}


WARNINGS = {
    "fallback_segmentation": "Из-за сбоя не удалось выделить лист.",
    "fallback_crop": "Из-за сбоя не удалось проверить выделенный лист.",
}


def decide(first, second, failed_stage=None):
    if failed_stage:
        if "fallback_" + failed_stage not in WARNINGS or first not in (
            "apple_scab",
            "apple_rust",
            "no_visible_symptoms",
        ):
            raise RuntimeError("No usable first prediction")
        return first, "fallback_" + failed_stage
    value = first if second is None else second
    if value not in LABELS:
        value = "other_or_unknown"
    source = "original" if second is None else "crop"
    if value in ("other_or_unknown", "insufficient_image"):
        source = "retake"
    return value, source
