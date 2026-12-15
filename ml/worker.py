"""Persistent subprocess protocol: JSON lines on stdout, framed image bytes on stdin."""

import json
import sys

from ml.contract import Fault, decode_image, profiles
from ml.models.baseline import Baseline


def worker(profile_id, stream, send):
    def error(exc, loading=False):
        if isinstance(exc, Fault):
            fault = exc
        elif type(exc).__name__ in {"OutOfMemoryError", "CudaOutOfMemoryError"}:
            fault = Fault("GPU_OOM", "Q0" if loading else "inference")
        else:
            fault = Fault("MODEL_UNAVAILABLE" if loading else "INFERENCE_FAILED")
        send(
            {
                "error": fault.code,
                "stage": fault.stage,
                "exception_type": type(exc).__name__,
                "validation_reason": fault.reason,
            }
        )
        return fault

    try:
        model = Baseline(profiles()[profile_id])
    except Exception as exc:
        error(exc, loading=True)
        return
    send({"ready": model.runtime})
    while header := stream.readline():
        try:
            crop, size = json.loads(header)
            with decode_image(stream.read(size)) as image:
                result, execution = model.generate(image, crop, lambda data: send({"event": data}))
            send({"result": result, "execution": execution})
        except Exception as exc:
            if error(exc).code not in {"CONTEXT_LIMIT", "OUTPUT_REJECTED", "INVALID_IMAGE"}:
                return


if __name__ == "__main__":
    protocol = sys.stdout.buffer
    sys.stdout = sys.stderr

    def send(item):
        protocol.write(json.dumps(item, ensure_ascii=True).encode("ascii") + b"\n")
        protocol.flush()

    worker(sys.argv[1], sys.stdin.buffer, send)
