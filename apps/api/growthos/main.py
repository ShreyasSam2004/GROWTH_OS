"""HTTP application."""
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text

from growthos.config import get_settings
from growthos.core.db import system_session
from growthos.core.errors import DomainError
from growthos.core.ratelimit import client
from growthos.routers import auth, business, crm, email, growth, public, social

log = logging.getLogger("growthos.http")
_handler = logging.StreamHandler()
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
logging.getLogger("growthos").addHandler(_handler)
logging.getLogger("growthos").setLevel(logging.INFO)

app = FastAPI(title="GrowthOS API", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None,
              description="Browser requests that change data need the header `X-Requested-With: growthos`. Bearer tokens work without it.")
for r in (auth.router, business.router, growth.router, crm.router, social.router, email.router, public.router):
    app.include_router(r, prefix="/api")


@app.middleware("http")
async def common(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    rid, started = request.headers.get("x-request-id", "")[:64] or uuid.uuid4().hex[:16], time.monotonic()
    try:
        res = await call_next(request)
    except Exception:
        log.exception("unhandled error request_id=%s path=%s", rid, request.url.path)
        res = JSONResponse({"error": {"code": "internal", "message": "Something went wrong on our side. Try again.", "retryable": True, "request_id": rid}}, 500)
    res.headers.update({"X-Request-ID": rid, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin", "X-Frame-Options": "DENY"})
    res.headers.setdefault("Cache-Control", "no-store")
    log.info("%s %s %s %.0fms request_id=%s", request.method, request.url.path, res.status_code, (time.monotonic() - started) * 1000, rid)
    return res


@app.exception_handler(DomainError)
def domain_error(_: Request, e: DomainError) -> JSONResponse:
    return JSONResponse({"error": e.as_dict()}, e.status)


def _readable(errors: Any) -> JSONResponse:
    items = [{"field": ".".join(str(x) for x in e["loc"] if x not in ("body", "query")), "message": e["msg"].removeprefix("Value error, ")} for e in errors]
    first = items[0] if items else {"field": "", "message": "Check the form"}
    label = first["field"].split(".")[-1].replace("_", " ").capitalize()
    return JSONResponse({"error": {"code": "invalid", "message": f"{label}: {first['message']}" if label else first["message"], "retryable": False, "errors": items}}, 422)


@app.exception_handler(RequestValidationError)
def request_invalid(_: Request, e: RequestValidationError) -> JSONResponse:
    return _readable(e.errors())


@app.exception_handler(ValidationError)
def model_invalid(_: Request, e: ValidationError) -> JSONResponse:
    return _readable(e.errors())


@app.get("/api/health", tags=["Operations"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/ready", tags=["Operations"])
def ready() -> JSONResponse:
    checks = {}
    try:
        with system_session() as db:
            db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "unavailable"
    try:
        client().ping()
        checks["queue"] = "ok"
    except Exception:
        checks["queue"] = "unavailable"
    return JSONResponse({"checks": checks, "environment": get_settings().environment}, 200 if set(checks.values()) == {"ok"} else 503)
