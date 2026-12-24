"""FastAPI app factory and importable app object for Handy.

Reads deploy settings at call time, mounts every router, serves GET /health
(healthy only when the store under HANDY_DATA_DIR answers) and GET / with the
responsive page assets inlined into the HTML.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse

from . import answers, audit, auth, awards, bids, certificates, config, db, exports, invoices, jobs, ledger
from . import money, notifications, payments, security
from .adapters import evidence_verifier_adapter  # noqa: F401  (used by audit/certificates)

OPEN_ROUTES = {
    ("GET", "/health"),
    ("GET", "/"),
    ("POST", "/v1/auth/signup"),
    ("POST", "/v1/auth/signin"),
}

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _money_error_response(exc):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


async def _money_error_handler(request: Request, exc: Exception):
    return _money_error_response(exc)


def create_app() -> FastAPI:
    application = FastAPI(title="Handy", docs_url=None, redoc_url=None, openapi_url=None)

    @application.middleware("http")
    async def sign_in_gate(request: Request, call_next):
        method = request.method.upper()
        path = request.url.path
        if (method, path) in OPEN_ROUTES:
            return await call_next(request)
        header = request.headers.get("authorization") or ""
        parts = header.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            return JSONResponse(status_code=401,
                                content={"detail": "sign-in required: Authorization: Bearer <token>"})
        return await call_next(request)

    # Deploy-setting and store errors answered without inventing a figure.
    from factory_stamped import money_settings
    application.add_exception_handler(money_settings.MoneySettingMissing, _money_error_handler)
    application.add_exception_handler(money_settings.MoneySettingInvalid, _money_error_handler)
    application.add_exception_handler(config.ConfigError, _money_error_handler)
    application.add_exception_handler(db.StoreUnavailable, _money_error_handler)

    @application.exception_handler(money.MoneyError)
    async def _money_value_error(request: Request, exc: money.MoneyError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @application.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        parts = []
        for err in exc.errors():
            loc = [str(x) for x in err.get("loc", []) if x not in ("body", "query", "path")]
            parts.append(f"{'.'.join(loc) or 'request'}: {err.get('msg', 'invalid')}")
        return JSONResponse(status_code=422, content={"detail": "; ".join(parts) or "invalid request"})

    application.include_router(auth.router)
    application.include_router(certificates.router)
    application.include_router(jobs.router)
    application.include_router(bids.router)
    application.include_router(awards.router)
    application.include_router(payments.router)
    application.include_router(invoices.router)
    application.include_router(ledger.router)
    application.include_router(exports.router)
    application.include_router(audit.router)
    application.include_router(notifications.router)
    application.include_router(answers.router)

    @application.get("/health")
    def health():
        try:
            info = db.probe()
            return {"status": "healthy", "store": info["store"], "detail": "store answered"}
        except Exception as exc:
            return JSONResponse(
                status_code=503,
                content={"status": "unhealthy", "store": str(config.data_dir()),
                         "detail": str(exc)},
            )

    @application.get("/", response_class=HTMLResponse)
    def index():
        try:
            html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
            css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
            js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        except OSError:
            return HTMLResponse(
                "<!doctype html><html><head><title>Handy</title></head>"
                "<body><h1>Handy</h1><p>Handy is starting up.</p></body></html>"
            )
        html = html.replace(
            '<link rel="stylesheet" href="/static/styles.css">',
            f"<style>\n{css}\n</style>",
        )
        html = html.replace(
            '<script src="/static/app.js"></script>',
            f"<script>\n{js}\n</script>",
        )
        return HTMLResponse(html)

    return application


app = create_app()
