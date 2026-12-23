"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import weakref
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from spyderweb import __version__
from spyderweb.api.auth import AuthMiddleware, check_role
from spyderweb.api.routes import (
    accounts,
    alerts,
    backups,
    events,
    live,
    recordings,
    subjects,
    system,
)
from spyderweb.api.runtime import Runtime
from spyderweb.config import Settings, load_settings

# Every runtime made in this process, so stopping the server can tell them all at once.
_RUNTIMES: weakref.WeakSet[Runtime] = weakref.WeakSet()


def stop_open_connections() -> None:
    """The server is stopping: end live video and event connections now. The server waits
    for open connections before it shuts the app down, so this can't wait until then."""
    for runtime in list(_RUNTIMES):
        runtime.closing.set()


def create_app(settings: Settings | None = None, warm_up: bool = True) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runtime = app.state.runtime
        runtime.bus.bind(asyncio.get_running_loop())
        if warm_up:
            runtime.warm_up()
        runtime.start_cleanup()  # background thread: startup does not wait for it
        runtime.start_page_watch()  # turns cameras off when nobody has SightTrack open
        runtime.start_picture_rules()  # deletes sighting pictures whose time is up
        runtime.backups.start_daily()  # one backup a day, when backups are turned on
        yield
        runtime.shutdown()

    app = FastAPI(
        title="SightTrack API",
        version=__version__,
        lifespan=lifespan,
        dependencies=[Depends(check_role)],  # what each role may use, checked on every route
    )
    app.state.settings = settings
    app.state.runtime = Runtime(settings)
    _RUNTIMES.add(app.state.runtime)

    # Added first, so it runs after CORS: every request is checked before any route sees it.
    app.add_middleware(AuthMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.api.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_exception_handler(RequestValidationError, without_what_was_sent)
    for module in (accounts, system, subjects, recordings, live, alerts, events, backups):
        app.include_router(module.router, prefix="/api")
    return app


async def without_what_was_sent(request: Request, error: Exception) -> JSONResponse:
    """A request that doesn't fit is refused without repeating what was sent: it may hold a
    password."""
    assert isinstance(error, RequestValidationError)
    kept = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in error.errors()]
    return JSONResponse({"detail": jsonable_encoder(kept)}, status_code=422)
