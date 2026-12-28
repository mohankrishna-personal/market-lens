"""FastAPI application: token guard, host check, JSON safety net, static UI."""
from __future__ import annotations

import hmac
import json
import logging
import math
import os
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from . import config
from .api.routes import router
from .api.routes_docs import router as docs_router
from .api.routes_notes import router as notes_router
from .api.routes_phone import router as phone_router
from .api.routes_portfolio import router as portfolio_router
from .api.routes_pulse import router as pulse_router
from .api.routes_technicals import router as technicals_router
from .api.routes_templates import router as templates_router
from .db import duck, sqlite
from .ingest.jobs import runner
from .providers import llm
from .services import documents, phone, snapshot

log = logging.getLogger("marketlens.app")


def clean_json(obj):
    """Never emit NaN, Infinity, numpy scalars or raw dates: the UI shows '—' for null."""
    if obj is None or isinstance(obj, str | bool | int):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): clean_json(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple | set):
        return [clean_json(v) for v in obj]
    if isinstance(obj, datetime | date):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    if hasattr(obj, "item"):                  # numpy scalar
        try:
            return clean_json(obj.item())
        except Exception:
            return None
    return str(obj)


class SafeJSONResponse(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(clean_json(content), ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


class Guard(BaseHTTPMiddleware):
    """Local-API security. On the Mac's loopback listener: loopback Host header only, and the per-launch session
    token on every /api call. On the phone listener (only when phone access is on, decision 94): the pairing key
    on every /api call, a few routes refused, and repeated wrong keys locked out."""

    def __init__(self, app, token: str, port: int | None):
        super().__init__(app)
        self.token = token
        self.port = port

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if phone.is_phone_request(request.scope):
            if path.startswith("/api/"):
                ip = request.client.host if request.client else "?"
                refused = phone.check(ip, request.headers.get("x-ml-token", ""), request.headers.get("user-agent"))
                if refused == "locked":
                    return JSONResponse({"detail": "Too many wrong keys from this device. Try again in 10 minutes."}, status_code=429)
                if refused:
                    return JSONResponse({"detail": {"message": "This phone is not paired with Market Lens, or its key was reset. "
                                                               "Scan the code in Settings → Phone access on your Mac.",
                                                    "phone": True}}, status_code=401)
                if phone.blocked(path):
                    return JSONResponse({"detail": "Not available from a phone: do this on the Mac."}, status_code=403)
        else:
            host = request.headers.get("host", "")
            name = host.rsplit(":", 1)[0] if ":" in host else host
            if name not in ("127.0.0.1", "localhost"):
                return JSONResponse({"detail": "This API only answers on 127.0.0.1."}, status_code=403)
            if path.startswith("/api/"):
                sent = request.headers.get("x-ml-token", "")
                if not hmac.compare_digest(sent.encode(), self.token.encode()):
                    return JSONResponse({"detail": "Missing or wrong session token."}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if path.startswith("/api/") or path == "/health":
            response.headers["Cache-Control"] = "no-store"
        return response


def create_app(token: str, static_dir: str | None = None, port: int | None = None, schedule: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config.ensure_dirs()
        duck.connect()
        sqlite.conn()
        try:
            snapshot.ensure()
        except Exception:
            log.exception("could not prepare the screener snapshot at startup")
        try:
            for fixed in documents.correct_periods():
                log.info("document %s moved from the quarter ending %s to %s", fixed["id"], fixed["from"], fixed["to"])
        except Exception:
            log.exception("could not check the documents' quarters at startup")
        runner.start(schedule=schedule)
        if schedule:
            phone.restore(app)                    # phone access left on: start its listener again
        yield
        phone.stop()
        runner.stop()
        llm.shutdown()
        duck.close()

    app = FastAPI(title="Market Lens (local)", version=config.APP_VERSION, docs_url=None, redoc_url=None,
                  openapi_url=None, default_response_class=SafeJSONResponse, lifespan=lifespan)
    app.add_middleware(Guard, token=token, port=port)

    @app.get("/health")
    def health(request: Request) -> dict:
        sent = request.headers.get("x-ml-token")
        body: dict = {"status": "ok", "app": "market-lens", "version": config.APP_VERSION}
        if sent is not None:
            body["token_ok"] = hmac.compare_digest(sent.encode(), token.encode())
        return body

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        return SafeJSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("unhandled error")
        return SafeJSONResponse({"detail": f"Something went wrong inside Market Lens: {type(exc).__name__}: {exc}"},
                                status_code=500)

    app.include_router(router)
    app.include_router(pulse_router)
    app.include_router(portfolio_router)
    app.include_router(docs_router)
    app.include_router(technicals_router)
    app.include_router(templates_router)
    app.include_router(notes_router)
    app.include_router(phone_router)

    root = Path(static_dir) if static_dir else None
    if root and (root / "index.html").exists():
        if (root / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(404, "No such API route.")
            candidate = (root / full_path).resolve()
            if full_path and candidate.is_file() and root.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(root / "index.html", headers={"Cache-Control": "no-store"})
    else:
        @app.get("/", include_in_schema=False)
        def no_ui() -> Response:
            return Response(
                "Market Lens backend is running. The interface has not been built yet: run ./scripts/dev.sh for "
                "development, or ./scripts/build-macos.sh for the app.", media_type="text/plain")

    return app


def app_from_env() -> FastAPI:
    token = os.environ.get("ML_TOKEN", "")
    if not token:
        raise RuntimeError("ML_TOKEN is not set")
    port = int(os.environ["ML_PORT"]) if os.environ.get("ML_PORT") else None
    return create_app(token, os.environ.get("ML_STATIC_DIR"), port,
                      schedule=os.environ.get("ML_NO_SCHEDULE") != "1")
