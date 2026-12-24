import asyncio
import json
import logging
import os

import httpx

from . import config

STAGES = ("original", "segmentation", "crop")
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


async def run(data, uid, scenario, progress):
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
        async for line in reply.aiter_lines():
            event = json.loads(line)
            if event.get("stage") in STAGES:
                progress(event["stage"])
            elif "first" in event:
                if event.get("failed_stage"):
                    return event["first"], None, event["failed_stage"]
                return event["first"], event["second"]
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
