"""Inputs and reference labels stay on the evaluation side of the HTTP boundary."""

import hashlib
import json
from io import BytesIO
from pathlib import Path

from PIL import ImageFilter

from ml.contract import decode_image
from experiments.run_probe import DEFAULT_CLASSES, STATUSES


def load_cases(path):
    cases = json.loads(path.read_text(encoding="utf-8-sig"))
    seen = set()
    if not isinstance(cases, list) or not cases:
        raise ValueError("Expected a nonempty case manifest")
    for case in cases:
        cid = case["id"]
        if not isinstance(cid, str) or not cid or cid in seen:
            raise ValueError("Expected unique case ids")
        seen.add(cid)
        if case["crop"] not in DEFAULT_CLASSES or case["label"] not in (
            set(DEFAULT_CLASSES[case["crop"]]) | (STATUSES - {"suspected_disease"})
        ):
            raise ValueError(f"{cid}: invalid crop or reference label")
        if "image" in case:
            case["image"] = path.parent / case["image"]
        elif not case.get("sam3_error"):
            raise ValueError(f"{cid}: missing image")
    return cases


def image_bytes(case):
    data = case["image"].read_bytes()
    if case.get("sha256") and hashlib.sha256(data).hexdigest() != case["sha256"]:
        raise ValueError(f"{case['id']}: image hash mismatch")
    transform = case.get("transform")
    if transform is None:
        return data
    if transform != "blur64":
        raise ValueError(f"Unknown transform {transform}")
    with decode_image(data) as image:
        buffer = BytesIO()
        image.filter(ImageFilter.GaussianBlur(radius=64)).save(buffer, format="PNG")
        return buffer.getvalue()
