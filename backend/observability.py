"""Bounded local operational telemetry. No photo, prompt, cookie or raw model output."""

import logging
import math
import time
from collections import deque
from datetime import UTC, datetime

from .limits import INPUT, OUTPUT, usage

history = deque(maxlen=100)
log = logging.getLogger("uvicorn.error")


class Trace:
    def __init__(self, uid, mode):
        self.start = time.monotonic()
        self.row = dict(
            id=uid,
            mode=mode,
            at=datetime.now(UTC).isoformat(timespec="seconds"),
            spans=[],
            alerts=[],
            state="running",
            ms=None,
        )
        history.appendleft(self.row)

    def close(self):
        if self.row["spans"]:
            span = self.row["spans"][-1]
            span["ms"] = round(1000 * (time.monotonic() - self.start)) - span["offset"]

    def stage(self, name):
        self.close()
        self.row["spans"].append(
            dict(
                name=name, offset=round(1000 * (time.monotonic() - self.start)), ms=None, usage=None
            )
        )

    def alert(self, code):
        if code not in self.row["alerts"]:
            self.row["alerts"].append(code)
            log.warning("diagnosis=%s alert=%s", self.row["id"], code)

    def tokens(self, counts):
        self.row["spans"][-1]["usage"] = counts
        if counts["input_tokens"] >= INPUT * 0.9 or counts["output_tokens"] >= OUTPUT * 0.9:
            self.alert("TOKEN_HIGH")

    def finish(self, ms, source, error):
        self.close()
        self.row.update(ms=ms, state=error or source)
        if error or (source or "").startswith("fallback"):
            self.alert(error or source)
        if ms > 20000:
            self.alert("SLOW_20S")
        log.info("diagnosis=%s state=%s ms=%d", self.row["id"], self.row["state"], ms)


def snapshot():
    rows = list(history)
    durations = sorted(r["ms"] for r in rows if r["ms"] is not None)
    counts = [s["usage"] for r in rows for s in r["spans"] if s["usage"]]
    return dict(
        total=len(rows),
        errors=sum(r["state"] == "INFERENCE_FAILED" for r in rows),
        p95_ms=durations[math.ceil(0.95 * len(durations)) - 1] if durations else None,
        tokens=sum(map(usage, counts)) if counts else None,
        measured_calls=len(counts),
        alerts=sum(len(r["alerts"]) for r in rows),
        traces=rows,
    )
