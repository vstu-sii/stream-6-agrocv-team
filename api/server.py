"""Async loopback service implementing api/openapi.yaml. Run with python -m api.server."""

import argparse
import asyncio
import hashlib
import hmac
import os
import secrets
from contextlib import asynccontextmanager
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import UUID, uuid4

from aiohttp import web

from ml.contract import (
    FALLBACK,
    MAX_BODY,
    MAX_FILE,
    PRIMARY,
    RETRYABLE,
    VERSION,
    Fault,
    decode_image,
    profiles,
)
from ml.models.baseline import DEFAULT_CLASSES, PROMPT_VERSION, TAXONOMY
from ml.runtime import Runtime
from ml.tracing import Tracing


def uuid_field(value):
    try:
        canonical = str(UUID(value))
        if value.lower() != canonical:
            raise ValueError
        return canonical
    except (ValueError, TypeError, AttributeError):
        raise Fault("INVALID_REQUEST") from None


def parse_form(body, content_type):
    # Bounded in-memory parsing also keeps large uploads out of temporary files.
    try:
        msg = BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: " + content_type.encode("ascii") + b"\r\n\r\n" + body
        )
        if not msg.is_multipart() or msg.defects:
            raise Fault("INVALID_REQUEST")
        fields = {}
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if (
                part.defects
                or part.is_multipart()
                or part.get_content_disposition() != "form-data"
                or name not in {"request_id", "parent_request_id", "crop", "profile", "image"}
                or name in fields
            ):
                raise Fault("INVALID_REQUEST")
            data = part.get_payload(decode=True)
            if name == "image":
                media = part.get_content_type()
                if media not in {"image/jpeg", "image/png"}:
                    raise Fault("UNSUPPORTED_MEDIA_TYPE")
                if len(data) > MAX_FILE:
                    raise Fault("INPUT_TOO_LARGE")
                fields["image"] = data
            else:
                if part.get_filename() is not None or len(data) > 100:
                    raise Fault("INVALID_REQUEST")
                fields[name] = data.decode("utf-8")
    except (ValueError, TypeError, UnicodeError):
        raise Fault("INVALID_REQUEST") from None
    if (
        not {"request_id", "crop", "image"} <= fields.keys()
        or fields["crop"] not in DEFAULT_CLASSES
    ):
        raise Fault("INVALID_REQUEST")
    fields["request_id"] = uuid_field(fields["request_id"])
    if "parent_request_id" in fields:
        fields["parent_request_id"] = uuid_field(fields["parent_request_id"])
    if fields.setdefault("profile", PRIMARY) not in {PRIMARY, FALLBACK}:
        raise Fault("INVALID_REQUEST")
    return fields


def image_size(data):
    with decode_image(data) as image:
        return list(image.size)


class Service:
    def __init__(self, token, traces, runtime=None):
        self.token = token
        self.traces = traces
        self.runtime = runtime or Runtime()
        self.session = str(uuid4())
        self.active = None
        self.registry = {}
        self.profiles = profiles()

    @web.middleware
    async def authorize(self, request, handler):
        value = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(value, ("Bearer " + self.token).encode()):
            fault = Fault("UNAUTHORIZED")
            self.traces.rejected(fault, self.session)
            return web.json_response(fault.envelope(), status=401)
        try:
            return await handler(request)
        except web.HTTPRequestEntityTooLarge:
            fault = Fault("INPUT_TOO_LARGE")
        except Fault as exc:
            fault = exc
        self.traces.rejected(fault, self.session)
        return web.json_response(fault.envelope(), status=fault.status)

    async def health(self, _request):
        runtime = self.runtime
        return web.json_response(
            dict(
                api_version=VERSION,
                session_id=self.session,
                worker_state=runtime.state,
                loaded_profile=runtime.loaded,
                active_request_id=self.active,
            )
        )

    async def models(self, _request):
        return web.json_response(
            {
                "primary": self.profiles[PRIMARY].public(),
                "fallback": self.profiles[FALLBACK].public(),
            }
        )

    def fallback_allowed(self, entry):
        fallback = self.profiles[FALLBACK]
        return (
            entry["profile"] == PRIMARY
            and entry.get("error") in RETRYABLE
            and not entry.get("child")
            and fallback.qualified
            and fallback.available()
        )

    async def analysis(self, request):
        if request.content_type.lower() != "multipart/form-data":
            raise Fault("UNSUPPORTED_MEDIA_TYPE")
        if request.content_length is not None and request.content_length > MAX_BODY:
            raise Fault("INPUT_TOO_LARGE")
        body = await request.read()
        if len(body) > MAX_BODY:
            raise Fault("INPUT_TOO_LARGE")
        fields = await asyncio.to_thread(parse_form, body, request.headers["Content-Type"])
        rid, parent = fields["request_id"], fields.get("parent_request_id")
        profile = self.profiles[fields["profile"]]
        data, crop = fields["image"], fields["crop"]
        digest = hashlib.sha256(data).hexdigest()
        attempt = None
        offer = False
        try:
            if rid in self.registry:
                raise Fault("DUPLICATE_REQUEST")
            if self.active is not None:
                raise Fault("BUSY")
            if profile.profile == FALLBACK and not profile.qualified:
                raise Fault("FALLBACK_NOT_QUALIFIED")
            if parent:
                previous = self.registry.get(parent)
                if (
                    profile.profile != FALLBACK
                    or not previous
                    or not self.fallback_allowed(previous)
                    or (crop, digest) != (previous["crop"], previous["sha256"])
                ):
                    raise Fault("INVALID_PARENT")
            attempt = str(uuid4())
            entry = {"profile": profile.profile, "crop": crop, "sha256": digest}
            self.registry[rid] = entry
            if parent:
                self.registry[parent]["child"] = rid
            self.active = rid
            info = {
                **entry,
                "session_id": self.session,
                "request_id": rid,
                "attempt_id": attempt,
                "parent_request_id": parent,
                "model_revision": profile.revision,
                "prompt_version": PROMPT_VERSION,
                "taxonomy_version": TAXONOMY,
                "schema_version": VERSION,
            }
            with self.traces.attempt(info) as record:
                record({"oriented_size": await asyncio.to_thread(image_size, data)})
                answer = await self.runtime.analyze(profile, crop, data, record)
                record({**answer["execution"], "result": answer["result"]})
            return web.json_response(
                {
                    "request_id": rid,
                    "attempt_id": attempt,
                    "parent_request_id": parent,
                    "crop": crop,
                    **answer,
                }
            )
        except Fault as exc:
            if attempt:
                entry["error"] = exc.code
                offer = self.fallback_allowed(entry)
            else:
                self.traces.rejected(exc, self.session, rid)
            return web.json_response(exc.envelope(rid, attempt, offer), status=exc.status)
        except Exception:
            fault = Fault("INFERENCE_FAILED")
            if attempt:
                entry["error"] = fault.code
            return web.json_response(fault.envelope(rid, attempt), status=fault.status)
        finally:
            if attempt:
                self.active = None

    async def close(self, _app):
        await self.runtime.close()
        self.traces.close()


def create_app(service):
    app = web.Application(client_max_size=MAX_BODY + 1, middlewares=[service.authorize])
    app.router.add_get("/v1/health", service.health)
    app.router.add_get("/v1/models", service.models)
    app.router.add_post("/v1/analyses", service.analysis)
    app.on_cleanup.append(service.close)
    return app


@asynccontextmanager
async def local_service(port, directory):
    token = secrets.token_urlsafe(32)
    service = Service(token, Tracing(directory / "traces.jsonl"))
    runner = web.AppRunner(create_app(service), access_log=None, handler_cancellation=False)
    await runner.setup()
    path = directory / "session.token"
    try:
        await web.TCPSite(runner, "127.0.0.1", port).start()
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as file:
            file.write(token)
        yield runner.addresses[0][1]
    finally:
        await runner.cleanup()
        if path.is_file() and path.read_text(encoding="ascii") == token:
            path.unlink()


async def serve(port, directory):
    async with local_service(port, directory) as bound:
        print(
            f"AgroCV http://127.0.0.1:{bound} | token file: {directory / 'session.token'}",
            flush=True,
        )
        await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--run-dir", type=Path, default=Path("runs/lab3"))
    args = parser.parse_args()
    try:
        asyncio.run(serve(args.port, args.run_dir))
    except KeyboardInterrupt:
        pass
