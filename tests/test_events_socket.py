"""The live-events connection: closed tabs are noticed straight away, stopping the server
ends every connection, closing a connection that is already gone is quiet, and real errors
still show."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import WebSocketDisconnect
from starlette.websockets import WebSocketDisconnected, WebSocketState

from spyderweb.api.app import create_app, stop_open_connections
from spyderweb.api.events import EventBus
from spyderweb.api.pages import OpenPages
from spyderweb.api.routes.events import close_quietly, events
from spyderweb.cli import StoppingServer
from test_api import LocalClient, settings_in, signed_in


def wait_until(check, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return check()


@pytest.fixture
def client(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        yield signed_in(c)


def test_a_closed_tab_is_noticed_without_waiting_for_an_event(client):
    bus = client.app.state.runtime.bus
    with client.websocket_connect("/api/ws") as ws:
        assert ws.receive_json() == {"type": "hello"}
        assert len(bus._subscribers) == 1
    # Nothing is sent after the tab closed; the connection still ends at once.
    assert wait_until(lambda: not bus._subscribers)


def test_stopping_the_server_ends_every_open_connection(client):
    runtime = client.app.state.runtime
    with (
        client.websocket_connect("/api/ws") as first,
        client.websocket_connect("/api/ws") as second,
    ):
        first.receive_json()
        second.receive_json()
        stop_open_connections()  # what Ctrl+C does first
        for ws in (first, second):
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
    assert runtime.closing.is_set()
    assert wait_until(lambda: not runtime.bus._subscribers)


def test_ctrl_c_ends_connections_before_the_server_waits_for_them(tmp_path, monkeypatch):
    app = create_app(settings_in(tmp_path), warm_up=False)
    called = []
    monkeypatch.setattr("uvicorn.Server.handle_exit", lambda self, sig, frame: called.append(sig))
    server = StoppingServer.__new__(StoppingServer)
    server.handle_exit(2, None)
    assert app.state.runtime.closing.is_set() and called == [2]
    app.state.runtime.db.close()


def test_live_video_ends_when_the_server_stops(client):
    runtime = client.app.state.runtime
    runtime.sources["CAM-01"] = SimpleNamespace(status="online", latest_jpeg=b"\xff\xd8frame")
    threading.Timer(0.5, stop_open_connections).start()  # stop while the video is open
    started = time.monotonic()
    response = client.get("/api/sources/CAM-01/stream")  # returns once the stream has ended
    assert time.monotonic() - started < 3
    assert b"frame" in response.content
    runtime.sources.pop("CAM-01")


def test_closing_a_tab_leaves_nothing_in_the_log(client, caplog):
    caplog.set_level(logging.DEBUG)
    with client.websocket_connect("/api/ws") as ws:
        ws.receive_json()
    client.app.state.runtime.bus.publish("feed", message="after the tab closed")
    time.sleep(0.3)
    assert [r for r in caplog.records if r.levelno >= logging.ERROR or r.exc_info] == []


class FakeSocket:
    """A connection that fails as told; it never closes from the browser's side."""

    def __init__(self, send_error=None, close_error=None):
        db = SimpleNamespace(session_account=lambda session, when: "still signed in")
        runtime = SimpleNamespace(
            bus=EventBus(), closing=threading.Event(), db=db, pages=OpenPages()
        )
        self.scope = {"state": {"session": "a session"}}
        self.app = SimpleNamespace(state=SimpleNamespace(runtime=runtime))
        self.application_state = WebSocketState.CONNECTING
        self.client_state = WebSocketState.CONNECTED
        self.send_error, self.close_error = send_error, close_error
        self.close_calls = 0

    async def accept(self):
        self.application_state = WebSocketState.CONNECTED

    async def send_json(self, data):
        if self.send_error is not None:
            if isinstance(self.send_error, WebSocketDisconnect):
                self.application_state = WebSocketState.DISCONNECTED
            raise self.send_error

    async def receive(self):
        await asyncio.Event().wait()  # the browser stays

    async def close(self, code=1000):
        self.close_calls += 1
        if self.close_error is not None:
            raise self.close_error
        self.application_state = WebSocketState.DISCONNECTED


def test_the_browser_leaving_while_an_event_is_sent_is_quiet():
    socket = FakeSocket(send_error=WebSocketDisconnect(1006))
    asyncio.run(events(socket))  # no error
    assert socket.close_calls == 0  # already gone: nothing to close
    assert socket.app.state.runtime.bus._subscribers == {}


@pytest.mark.parametrize("gone", [WebSocketDisconnect(1006), WebSocketDisconnected("closed")])
def test_closing_a_connection_that_is_already_gone_is_quiet(gone):
    socket = FakeSocket(close_error=gone)
    socket.application_state = WebSocketState.CONNECTED  # Starlette hasn't noticed yet
    asyncio.run(close_quietly(socket))
    assert socket.close_calls == 1


def test_a_real_error_while_sending_still_shows():
    socket = FakeSocket(send_error=ValueError("event can't be sent as JSON"))
    with pytest.raises(ValueError, match="can't be sent"):
        asyncio.run(events(socket))
    assert socket.close_calls == 1  # still closed properly
    assert socket.app.state.runtime.bus._subscribers == {}


def test_a_real_error_while_closing_still_shows():
    socket = FakeSocket(send_error=ValueError("boom"), close_error=OSError("disk"))
    with pytest.raises(OSError, match="disk"):
        asyncio.run(events(socket))
