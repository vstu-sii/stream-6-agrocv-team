from pydantic import BaseModel, StrictBool


class Feedback(BaseModel):
    helpful: StrictBool


LABELS = {
    "apple_scab": "Возможна парша яблони",
    "apple_rust": "Возможна ржавчина яблони",
    "no_visible_symptoms": "На листе не видно явных признаков болезни",
    "insufficient_image": "Недостаточно данных для оценки",
    "other_or_unknown": "Не удалось определить состояние листа",
}


def decide(first, second):
    value = first if second is None else second
    if value not in LABELS:
        value = "other_or_unknown"
    source = "original" if second is None else "crop"
    if value in ("other_or_unknown", "insufficient_image"):
        source = "retake"
    return value, source
