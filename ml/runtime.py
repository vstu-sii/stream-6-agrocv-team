"""The API owns the watchdog and kills a stalled CUDA process before admitting more work."""

import asyncio
import json
import sys
import time

from ml.contract import Fault

LOAD_TIMEOUT = 180
INFERENCE_TIMEOUT = 120


class Runtime:
    def __init__(self):
        self.process = None
        self.loaded = None
        self.state = "unloaded"
        self.metadata = {}

    async def close(self):
        process = self.process
        self.state = "recovering"
        if process is not None:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await process.wait()
        self.process = self.loaded = None
        self.metadata = {}
        self.state = "unloaded"

    async def read(self, record):
        line = await self.process.stdout.readline()
        if not line:
            raise EOFError
        item = json.loads(line)
        if "error" in item:
            record(
                {
                    "exception_type": item["exception_type"],
                    "validation_reason": item.get("validation_reason"),
                }
            )
            raise Fault(item["error"], item["stage"])
        return item

    async def start(self, profile):
        self.process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "ml.worker",
            profile.profile,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=1024**2,
        )

    async def analyze(self, profile, crop, data, record):
        loading = True
        load_ms = 0
        try:
            if (
                self.loaded != profile.profile
                or self.process is None
                or self.process.returncode is not None
            ):
                await self.close()
                if not profile.available():
                    raise Fault("MODEL_UNAVAILABLE")
                self.state = "loading"
                start = time.perf_counter()
                async with asyncio.timeout(LOAD_TIMEOUT):
                    await self.start(profile)
                    self.metadata = (await self.read(record))["ready"]
                self.loaded = profile.profile
                load_ms = (time.perf_counter() - start) * 1000
            loading = False
            self.state = "busy"
            processing_start = time.perf_counter()
            record({**self.metadata, "load_ms": load_ms})
            async with asyncio.timeout(INFERENCE_TIMEOUT):
                self.process.stdin.write(json.dumps([crop, len(data)]).encode() + b"\n")
                self.process.stdin.write(data)
                await self.process.stdin.drain()
                while True:
                    item = await self.read(record)
                    if "event" in item:
                        record(item["event"])
                    else:
                        item["execution"]["load_ms"] = load_ms
                        item["execution"]["processing_ms"] = (
                            time.perf_counter() - processing_start
                        ) * 1000
                        self.state = "ready"
                        return item
        except TimeoutError:
            await self.close()
            raise Fault("MODEL_LOAD_TIMEOUT" if loading else "INFERENCE_TIMEOUT") from None
        except Fault as fault:
            if fault.code in {"CONTEXT_LIMIT", "OUTPUT_REJECTED"}:
                self.state = "ready"
            else:
                await self.close()
                self.state = "unavailable" if loading else "unloaded"
            raise
        except (OSError, EOFError, ValueError, KeyError):
            await self.close()
            raise Fault("MODEL_UNAVAILABLE" if loading else "INFERENCE_FAILED") from None
        except asyncio.CancelledError:
            await self.close()
            raise
