"""Prepare paired SAM3 leaf crops before starting Qwen. Run with the SAM3 Python."""

import argparse
import hashlib
import json
import math
import os
import time
from pathlib import Path

from ml.contract import decode_image

from experiments.lab3_data import image_bytes, load_cases


def leaf_box(output, size):
    scores = output["scores"].reshape(-1)
    if not scores.numel():
        raise ValueError("no_leaf")
    idx = int(scores.argmax())
    x1, y1, x2, y2 = output["boxes"][idx].tolist()
    w, h = size
    box = (
        max(0, math.floor(x1)),
        max(0, math.floor(y1)),
        min(w, math.ceil(x2)),
        min(h, math.ceil(y2)),
    )
    if box[2] <= box[0] or box[3] <= box[1]:
        raise ValueError("empty_box")
    return box


def load_segmenter(checkpoint):
    if checkpoint.is_dir():
        from transformers import Sam3Model, Sam3Processor

        model = Sam3Model.from_pretrained(checkpoint, local_files_only=True).to("cuda").eval()
        processor = Sam3Processor.from_pretrained(checkpoint, local_files_only=True)

        def segment(image):
            batch = processor(images=image, text="leaf", return_tensors="pt").to("cuda")
            return processor.post_process_instance_segmentation(
                model(**batch),
                threshold=0.5,
                mask_threshold=0.5,
                target_sizes=[(image.height, image.width)],
            )[0]

    else:
        from sam3.model.sam3_image_processor import Sam3Processor
        from sam3.model_builder import build_sam3_image_model

        model = build_sam3_image_model(
            checkpoint_path=str(checkpoint), load_from_HF=False, device="cuda"
        )
        processor = Sam3Processor(model, confidence_threshold=0.5)

        def segment(image):
            return processor.set_text_prompt(state=processor.set_image(image), prompt="leaf")

    return segment


def weights_digest(checkpoint):
    if checkpoint.is_file():
        with checkpoint.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()
    files = sorted(checkpoint.glob("*.safetensors"))
    if not files:
        raise FileNotFoundError("Expected sam3.pt or a Transformers snapshot with safetensors")
    digest = hashlib.sha256()
    for path in files:
        with path.open("rb") as file:
            digest.update(path.name.encode() + b"\0" + hashlib.file_digest(file, "sha256").digest())
    return digest.hexdigest()


def prepare(manifest, checkpoint, output):
    os.environ["HF_HUB_OFFLINE"] = "1"
    if not checkpoint.exists():
        raise FileNotFoundError("Set --checkpoint to a local SAM3 checkpoint")
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("SAM3 requires a CUDA device")
    cases = load_cases(manifest)
    weights_hash = weights_digest(checkpoint)
    start = time.perf_counter()
    segment = load_segmenter(checkpoint)
    torch.cuda.synchronize()
    load_ms = (time.perf_counter() - start) * 1000
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for index, case in enumerate(cases, 1):
        data = image_bytes(case)
        row = {k: case[k] for k in ("id", "label", "crop", "group") if k in case}
        row.update(
            source_sha256=hashlib.sha256(data).hexdigest(),
            sam3_checkpoint_sha256=weights_hash,
            sam3_load_ms=load_ms if index == 1 else 0,
        )
        start = time.perf_counter()
        try:
            with (
                decode_image(data) as image,
                torch.inference_mode(),
                torch.autocast("cuda", dtype=torch.bfloat16),
            ):
                prediction = segment(image)
                box = leaf_box(prediction, image.size)
                path = output / f"{index:04d}.png"
                image.crop(box).save(path)
                row.update(
                    image=path.name, box=box, sha256=hashlib.sha256(path.read_bytes()).hexdigest()
                )
        except (ValueError, RuntimeError) as exc:
            row["sam3_error"] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        row["sam3_ms"] = (time.perf_counter() - start) * 1000
        rows.append(row)
    (output / "cases.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(output / "cases.json")
    return int(any("sam3_error" in row for row in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/lab3_cases.json"))
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(prepare(args.manifest, args.checkpoint, args.out))
