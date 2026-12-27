import asyncio
import json
import logging
import os

import httpx

from . import config
from .guards import STAGES, InvalidEvent, Stream

SCENARIOS = {
    "success": ("apple_rust", "apple_scab"),
    "no_leaf": ("apple_scab", None),
    "blur": ("insufficient_image", None),
    "uncertain": ("apple_scab", "insufficient_image"),
    "healthy": ("no_visible_symptoms", "no_visible_symptoms"),
    "error": ("insufficient_image", "error"),
    "crop_error": ("apple_scab", "error"),
    "sam_error": ("apple_scab", None),
}


def client():
    return httpx.AsyncClient(
        base_url=config.HOST,
        headers={"Authorization": "Bearer " + config.TOKEN},
        timeout=httpx.Timeout(950, connect=5),
        trust_env=False,
    )


async def run(data, uid, scenario, progress, trace=None):
    if config.MODE == "mock":
        first, second = SCENARIOS[scenario]
        for stage in STAGES[: 2 if second is None else 3]:
            progress(stage)
            await asyncio.sleep(float(os.getenv("MOCK_DELAY", "1")))
        if scenario == "sam_error":
            return first, None, "segmentation"
        if second == "error":
            return first, None, "crop"
        return first, second
    async with client() as http, http.stream("POST", "/run/" + uid, content=data) as reply:
        reply.raise_for_status()
        stream = Stream()
        async for line in reply.aiter_lines():
            if len(line) > 2048:
                raise InvalidEvent
            event = json.loads(line)
            result = stream.accept(event)
            if result:
                if trace and (
                    "original" not in stream.counts
                    or (result[1] is not None and "crop" not in stream.counts)
                ):
                    trace.alert("USAGE_MISSING")
                return result
            if "stage" in event:
                progress(event["stage"])
            elif trace:
                trace.tokens(event["usage"])
    raise RuntimeError("host incomplete")


async def available():
    if config.MODE == "mock":
        return True
    try:
        async with client() as http:
            return (await http.get("/health", timeout=3)).status_code == 200
    except httpx.HTTPError:
        logging.warning("Host unavailable")
        return False
