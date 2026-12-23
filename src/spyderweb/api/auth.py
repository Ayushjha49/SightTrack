"""Who may use which address of the server. Everything is refused unless allowed here.

Every request (also photos, live video, the events connection and the API docs) needs a
signed-in session, except the few addresses the sign-in screen needs, which reveal nothing
about people or cameras. Changes and event connections from another website are refused,
and so is every request that doesn't name this computer as its address (the Host header):
a website whose address is pointed at 127.0.0.1 (DNS rebinding) would otherwise look like
this app to the browser.

Then the role: owners may use every address. Staff may use only the routes marked with
`staff_too`; anything not marked, including routes added later, is for owners only.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from fastapi import HTTPException, WebSocketException
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from spyderweb.accounts import SESSION_COOKIE, Account, now, token_hash

Endpoint = TypeVar("Endpoint", bound=Callable)

# (method, path) pairs anyone may use. Everything else needs a signed-in account.
PUBLIC = {
    ("GET", "/api/health"),
    ("GET", "/api/signin/state"),
    ("POST", "/api/setup"),
    ("POST", "/api/signin"),
}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

SESSION_CHECK_S = 1.0  # how often open live video and event connections check their session
SIGNED_OUT = 4401  # events connection closed because the session ended (like HTTP 401)
SIGN_IN_AGAIN = "Please sign in again."
ONLY_OWNERS = "Only an owner can do this."
OTHER_WEBSITE = "This came from another website, so SightTrack refused it."
OTHER_ADDRESS = "SightTrack answers only at this computer’s own address, so it refused this."

# The names a request may use for this computer, with any port.
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


# Routes staff may use too. Every other route is for owners only.
STAFF_TOO: set[Callable] = set()


def staff_too(endpoint: Endpoint) -> Endpoint:
    """Mark a route as one staff may use. Put it under the route's own decorator."""
    STAFF_TOO.add(endpoint)
    return endpoint


def check_role(connection: HTTPConnection) -> None:
    """Runs before every route (an app-wide dependency): owners may do everything, staff only
    what is marked `staff_too`."""
    account: Account | None = connection.scope.get("state", {}).get("account")
    if account is None:
        method = (
            "WEBSOCKET" if connection.scope["type"] == "websocket" else connection.scope["method"]
        )
        if (method, connection.scope["path"]) in PUBLIC:
            return
        refused, message = 401, SIGN_IN_AGAIN  # the middleware refuses these already
    elif account.role == "owner" or connection.scope.get("endpoint") in STAFF_TOO:
        return
    else:
        refused, message = 403, ONLY_OWNERS
    if connection.scope["type"] == "websocket":
        raise WebSocketException(code=SIGNED_OUT if refused == 401 else 1008, reason=message)
    raise HTTPException(refused, message)


def allowed_origins(app) -> set[str]:
    settings = app.state.settings
    port = settings.api.port
    hosts = ("127.0.0.1", "localhost", "[::1]")
    return set(settings.api.cors_origins) | {f"http://{h}:{port}" for h in hosts}


def to_this_computer(connection: HTTPConnection) -> bool:
    """The address the request was sent to is this computer's own: localhost, 127.0.0.1 or
    [::1], with any port. Anything else (or none) is refused."""
    host = connection.headers.get("host", "").strip().lower()
    if host.startswith("["):  # [::1]:8000
        name, _, rest = host.partition("]")
        name, port = name + "]", rest.removeprefix(":")
        if rest and not rest.startswith(":"):
            return False
    else:
        name, _, port = host.partition(":")
    return name in LOCAL_HOSTS and (port == "" or port.isdigit())


def from_this_app(app, connection: HTTPConnection) -> bool:
    """A browser says where a request comes from; only the app's own pages (allowed_origins)
    are accepted. A request without that (a script on this computer) is let through: it has
    no cookie from another website anyway."""
    headers = connection.headers
    if headers.get("sec-fetch-site") == "cross-site":
        return False
    origin = headers.get("origin")
    return origin is None or origin in allowed_origins(app)


def current_session(connection: HTTPConnection) -> str | None:
    token = connection.cookies.get(SESSION_COOKIE)
    return token_hash(token) if token else None


def session_account(app, session: str | None) -> Account | None:
    """The signed-in account, if the session hasn't ended. Checking it counts as use."""
    if session is None:
        return None
    return app.state.runtime.db.session_account(session, now())


class AuthMiddleware:
    """Checks every request before it reaches a route; refuses by default."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        app = scope["app"]
        connection = HTTPConnection(scope)
        websocket = scope["type"] == "websocket"
        method = "WEBSOCKET" if websocket else scope["method"]

        if not to_this_computer(connection):
            await refuse(scope, receive, send, 403, OTHER_ADDRESS)
            return
        if (websocket or method not in SAFE_METHODS) and not from_this_app(app, connection):
            await refuse(scope, receive, send, 403, OTHER_WEBSITE)
            return
        if (method, scope["path"]) in PUBLIC:  # exact paths: none of them takes a value
            await self.app(scope, receive, send)
            return
        session = current_session(connection)
        account = session_account(app, session)
        if account is None:
            await refuse(scope, receive, send, 401, SIGN_IN_AGAIN)
            return
        if not scope["path"].startswith("/api/") and account.role != "owner":
            await refuse(scope, receive, send, 403, ONLY_OWNERS)  # the API docs
            return
        state = scope.setdefault("state", {})
        state["account"], state["session"] = account, session
        await self.app(scope, receive, send)


async def refuse(scope: Scope, receive: Receive, send: Send, status: int, message: str) -> None:
    if scope["type"] == "websocket":
        code = SIGNED_OUT if status == 401 else 1008  # 1008: refused by policy
        await WebSocketClose(code=code, reason=message)(scope, receive, send)
        return
    await JSONResponse({"detail": message}, status_code=status)(scope, receive, send)
