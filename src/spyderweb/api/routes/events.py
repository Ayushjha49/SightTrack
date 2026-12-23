"""WebSocket of live events: alerts, feed lines, source status, scan progress."""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketDisconnected, WebSocketState

from spyderweb.api.auth import SESSION_CHECK_S, SIGNED_OUT, session_account, staff_too

router = APIRouter(tags=["events"])

STOP_CHECK_S = 0.2  # how often an open connection checks whether the server is stopping


@router.websocket("/ws")
@staff_too
async def events(socket: WebSocket) -> None:
    """Send events until the browser leaves, the session ends or the server stops.

    Four things run side by side: sending events, listening for the browser closing the
    connection (noticed straight away, not only at the next event), checking the session
    (an open page counts as use; when the session ends, the page is told to sign in again
    with close code 4401), and watching for the server stopping (then every connection is
    ended, so stopping never waits for them).
    """
    await socket.accept()
    runtime = socket.app.state.runtime
    session = socket.scope["state"]["session"]
    queue = runtime.bus.subscribe(session)
    runtime.pages.opened()  # a signed-in page is open (see api/pages.py)

    async def send() -> None:
        await socket.send_json({"type": "hello"})
        while True:
            await socket.send_json(await queue.get())

    async def listen() -> None:
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                return

    async def server_stopping() -> None:
        while not runtime.closing.is_set():
            await asyncio.sleep(STOP_CHECK_S)

    async def session_ended() -> None:
        while await asyncio.to_thread(session_account, socket.app, session) is not None:
            await asyncio.sleep(SESSION_CHECK_S)

    steps = (send, listen, server_stopping, session_ended)
    tasks = [asyncio.ensure_future(step()) for step in steps]
    signed_out = tasks[-1]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            error = task.exception()
            if error is not None and not isinstance(error, WebSocketDisconnect):
                raise error  # a real error: logged by the server
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        runtime.bus.unsubscribe(queue)
        runtime.pages.closed()
        ended = signed_out.done() and not signed_out.cancelled() and not signed_out.exception()
        await close_quietly(socket, SIGNED_OUT if ended else 1000)


async def close_quietly(socket: WebSocket, code: int = 1000) -> None:
    """Close our side of the connection, unless the browser has already gone.

    When the browser is closed, the connection may be gone before we close it: then there is
    nothing to close, and Starlette says so with WebSocketDisconnect (the connection dropped)
    or WebSocketDisconnected (it is closed already). Only those are ignored; any other error
    is real and goes on to be logged.
    """
    if (
        socket.application_state == WebSocketState.DISCONNECTED
        or socket.client_state == WebSocketState.DISCONNECTED
    ):
        return
    with contextlib.suppress(WebSocketDisconnect, WebSocketDisconnected):
        await socket.close(code)
