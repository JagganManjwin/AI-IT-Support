"""The FastAPI application: API under /api, the built console everywhere else."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from autoresolve import __version__
from autoresolve.api import routes_fleet, routes_intake, routes_meta, routes_runs
from autoresolve.endpoint.simulator import UnknownDevice, UnknownScenario
from autoresolve.itsm.base import ITSMError
from autoresolve.services import Services, build_services
from autoresolve.settings import PROJECT_ROOT, load_settings
from autoresolve.store.runs_repo import NotAwaitingApproval, RunNotFound
from autoresolve.store.sessions_repo import SessionConflict, SessionNotFound

WEB_DIST = PROJECT_ROOT / "web" / "dist"
_log = logging.getLogger(__name__)

_NOT_FOUND: dict[type[Exception], str] = {
    UnknownDevice: "device",
    UnknownScenario: "scenario",
    RunNotFound: "run",
    SessionNotFound: "session",
}
_CONFLICT: dict[type[Exception], str] = {
    NotAwaitingApproval: "not_awaiting_approval",
    SessionConflict: "session_conflict",
}


def create_app(services: Services | None = None, web_dist: Path = WEB_DIST) -> FastAPI:
    owned = services is None
    active = services if services is not None else build_services(load_settings())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if owned:
            active.close()

    app = FastAPI(title="AutoResolve", version=__version__, lifespan=lifespan)
    app.state.services = active
    app.add_middleware(
        CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"]
    )
    api = APIRouter(prefix="/api")
    for module in (routes_meta, routes_fleet, routes_intake, routes_runs):
        api.include_router(module.router)
    app.include_router(api)
    _add_error_handlers(app)
    _add_console(app, web_dist)
    return app


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _add_error_handlers(app: FastAPI) -> None:
    """Every error has the same shape, and none reveals internals."""

    async def not_found(request: Request, exc: Exception) -> JSONResponse:
        kind = _NOT_FOUND[type(exc)]
        return _error(404, f"{kind}_not_found", f"unknown {kind} {exc.args[0]}")

    async def conflict(request: Request, exc: Exception) -> JSONResponse:
        return _error(409, _CONFLICT[type(exc)], str(exc))

    async def itsm(request: Request, exc: Exception) -> JSONResponse:
        return _error(502, "itsm_error", "the ticketing system did not answer")

    async def invalid(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        problems = [f"{'.'.join(str(part) for part in e['loc'])}: {e['msg']}" for e in exc.errors()]
        return _error(422, "invalid_request", "; ".join(problems))

    async def http(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, StarletteHTTPException)
        return _error(exc.status_code, f"http_{exc.status_code}", str(exc.detail))

    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        _log.error("unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        return _error(500, "internal_error", "something went wrong; see the server log")

    for known in _NOT_FOUND:
        app.add_exception_handler(known, not_found)
    for known in _CONFLICT:
        app.add_exception_handler(known, conflict)
    app.add_exception_handler(ITSMError, itsm)
    app.add_exception_handler(RequestValidationError, invalid)
    app.add_exception_handler(StarletteHTTPException, http)
    app.add_exception_handler(Exception, unexpected)


def _add_console(app: FastAPI, web_dist: Path) -> None:
    """Serve the built console, falling back to index.html so that deep links work."""
    root = web_dist.resolve()
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def console(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, f"no such endpoint: /{path}")
        if not index.is_file():
            raise HTTPException(404, "the console is not built; run: make build")
        file = (root / path).resolve()
        # Never serve anything outside web/dist, whatever the path says.
        inside = file.is_relative_to(root) and file.is_file()
        return FileResponse(file if inside else index)
