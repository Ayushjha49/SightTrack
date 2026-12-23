"""Accounts, signing in and sessions (Stage 4, part 2)."""

from __future__ import annotations

import hashlib
import sqlite3
import statistics
import threading
import time
from types import SimpleNamespace

import pytest
import yaml
from starlette.websockets import WebSocketDisconnect
from typer.testing import CliRunner

import spyderweb.api.auth as auth_module
import spyderweb.api.routes.accounts as accounts_routes
from spyderweb.accounts import (
    SESSION_COOKIE,
    SESSION_IDLE_S,
    SESSION_MAX_S,
    WRONG_SIGN_IN,
    hash_password,
    password_matches,
    wait_after,
)
from spyderweb.api.app import create_app
from spyderweb.api.auth import OTHER_ADDRESS, OTHER_WEBSITE, SIGN_IN_AGAIN, SIGNED_OUT
from spyderweb.cli import app as cli
from spyderweb.storage.db import UPGRADES, Database
from test_api import TEST_PASSWORD, LocalClient, settings_in
from test_db_upgrades import version_of

OWNER_PASSWORD = "correct horse battery"
NEW_PASSWORD = "a brand new passphrase"
ALL_PASSWORDS = (OWNER_PASSWORD, NEW_PASSWORD, TEST_PASSWORD, "wrong password 1")


@pytest.fixture
def app(tmp_path):
    app = create_app(settings_in(tmp_path), warm_up=False)
    with LocalClient(app):
        yield app


@pytest.fixture
def clock(monkeypatch):
    """The time sessions and waits are measured by, moved forward by the test."""
    state = SimpleNamespace(now=time.time())
    for module in (auth_module, accounts_routes):
        monkeypatch.setattr(module, "now", lambda: state.now)
    return state


def browser(app) -> LocalClient:
    return LocalClient(app)


def make_owner(app, name="Asha", password=OWNER_PASSWORD) -> LocalClient:
    page = browser(app)
    made = page.post(
        "/api/setup", json={"name": name, "password": password, "password_again": password}
    )
    assert made.status_code == 201, made.text
    return page


def sign_in(app, name="Asha", password=OWNER_PASSWORD):
    page = browser(app)
    return page, page.post("/api/signin", json={"name": name, "password": password})


# The first owner ------------------------------------------------------------------------


def test_with_no_accounts_the_screen_offers_to_create_the_owner(app):
    page = browser(app)
    state = page.get("/api/signin/state").json()
    assert state == {"owner_needed": True, "models_installed": state["models_installed"]}
    short = {"name": "Asha", "password": "short", "password_again": "short"}
    assert page.post("/api/setup", json=short).json()["detail"] == (
        "Use a password of at least 10 characters."
    )
    different = {"name": "Asha", "password": OWNER_PASSWORD, "password_again": NEW_PASSWORD}
    assert "two passwords are different" in page.post("/api/setup", json=different).text
    blank = {"name": "  ", "password": OWNER_PASSWORD, "password_again": OWNER_PASSWORD}
    assert page.post("/api/setup", json=blank).json()["detail"] == "Type a name."

    owner = make_owner(app)
    assert owner.get("/api/session").json() == {"id": 1, "name": "Asha", "role": "owner"}
    assert page.get("/api/signin/state").json()["owner_needed"] is False
    again = browser(app).post(
        "/api/setup",
        json={"name": "Mallory", "password": NEW_PASSWORD, "password_again": NEW_PASSWORD},
    )
    assert again.status_code == 409 and "already has an owner" in again.text
    assert [a.name for a in app.state.runtime.db.list_accounts()] == ["Asha"]


def test_two_people_creating_the_owner_at_once_make_one_account(app):
    start = threading.Barrier(2)
    codes: list[int] = []

    def go(name):
        page = browser(app)
        start.wait()
        body = {"name": name, "password": OWNER_PASSWORD, "password_again": OWNER_PASSWORD}
        codes.append(page.post("/api/setup", json=body).status_code)

    threads = [threading.Thread(target=go, args=(n,)) for n in ("Asha", "Ben")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [201, 409]
    assert app.state.runtime.db.count_accounts() == 1


def test_the_session_cookie_is_random_httponly_strict_and_only_its_hash_is_saved(app, tmp_path):
    owner = make_owner(app)
    _, again = sign_in(app)
    cookies = [again.headers["set-cookie"]]
    for header in cookies:
        assert header.startswith(f"{SESSION_COOKIE}=")
        assert "HttpOnly" in header and "SameSite=strict" in header and "Path=/" in header
        assert f"Max-Age={SESSION_MAX_S}" in header
    token = owner.cookies[SESSION_COOKIE]
    assert len(token) >= 43 and token != again.cookies[SESSION_COOKIE]
    saved = [r[0] for r in app.state.runtime.db._read("SELECT token_hash FROM sessions")]
    assert hashlib.sha256(token.encode()).hexdigest() in saved
    assert not any(token.encode() in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())


def test_a_password_is_saved_only_as_a_salted_scrypt_hash(app):
    make_owner(app)
    make_owner_twin = app.state.runtime.db.add_account(
        "Ben", hash_password(OWNER_PASSWORD), "staff", "Asha"
    )
    rows = app.state.runtime.db._read("SELECT name, password_hash FROM accounts")
    hashes = {r["name"]: r["password_hash"] for r in rows}
    assert hashes["Asha"].startswith("scrypt$32768$8$1$")
    assert hashes["Asha"] != hashes[make_owner_twin.name]  # same password, different salt
    assert all(password_matches(OWNER_PASSWORD, h) for h in hashes.values())
    assert not password_matches("Correct horse battery", hashes["Asha"])


# Signing in --------------------------------------------------------------------------------


def test_names_are_matched_however_they_are_written(app):
    make_owner(app, name="Asha Rai")
    page, answer = sign_in(app, name="  asha   RAI ")
    assert answer.status_code == 200 and page.get("/api/session").json()["name"] == "Asha Rai"


def test_wrong_name_and_wrong_password_get_the_same_message(app):
    make_owner(app)
    _, wrong_password = sign_in(app, password="wrong password 1")
    _, wrong_name = sign_in(app, name="Nobody", password="wrong password 1")
    assert wrong_password.status_code == wrong_name.status_code == 401
    assert wrong_password.json() == wrong_name.json() == {"detail": WRONG_SIGN_IN}
    log = [e for e in app.state.runtime.db.audit_log() if e.action == "Sign in failed"]
    assert {(e.operator, e.outcome) for e in log} == {
        ("Asha", "Wrong password"),
        ("(no account)", "No account with the name typed"),
    }
    assert not any("Nobody" in f"{e.operator}{e.subject}{e.outcome}" for e in log)


def test_wrong_name_and_wrong_password_take_the_same_time(app):
    make_owner(app)

    def timed(name, i):
        started = time.perf_counter()
        sign_in(app, name=name, password=f"wrong password {i}")
        return time.perf_counter() - started

    sign_in(app, name="warm up", password="wrong password")  # makes the stand-in hash
    known = [timed("Asha", i) for i in range(4)]  # fewer than 5: no waiting yet
    unknown = [timed(f"Nobody {i}", i) for i in range(4)]
    ratio = statistics.median(known) / statistics.median(unknown)
    assert 0.6 < ratio < 1.6, (known, unknown)


def test_after_five_wrong_tries_a_name_waits_longer_each_time_up_to_five_minutes(app, clock):
    make_owner(app)
    for _ in range(4):
        assert sign_in(app, password="wrong password 1")[1].status_code == 401
    fifth = sign_in(app, password="wrong password 1")[1]
    assert (
        fifth.json()["detail"] == f"{WRONG_SIGN_IN} Wait 30 seconds before trying this name again."
    )
    # Even the right password waits; the wait belongs to the name, not to who is asking.
    waiting = sign_in(app)[1]
    assert waiting.status_code == 429
    assert (
        waiting.json()["detail"] == "Too many wrong tries with this name. Try again in 30 seconds."
    )
    assert sign_in(app, name="Ben", password="wrong password 1")[1].status_code == 401

    waits = []
    for _ in range(6):
        clock.now += 301
        detail = sign_in(app, password="wrong password 1")[1].json()["detail"]
        waits.append(detail.removeprefix(f"{WRONG_SIGN_IN} Wait ").split(" before")[0])
    assert waits == ["1 minute", "2 minutes", "4 minutes", "5 minutes", "5 minutes", "5 minutes"]
    assert [wait_after(n) for n in (4, 5, 6, 7, 8, 9, 50)] == [0, 30, 60, 120, 240, 300, 300]

    clock.now += 301  # never for good: after the wait, the right password works
    page, answer = sign_in(app)
    assert answer.status_code == 200
    clock.now += 1
    assert sign_in(app, password="wrong password 1")[1].json()["detail"] == WRONG_SIGN_IN


def count_password_checks(monkeypatch) -> list[int]:
    checked: list[int] = []

    def counting(password, stored):
        checked.append(1)
        return password_matches(password, stored)

    monkeypatch.setattr(accounts_routes, "password_matches", counting)
    return checked


def all_at_once(n: int, new_page, send) -> list[int]:
    """Send `n` requests at the same moment, each from its own page; their status codes."""
    start = threading.Barrier(n)
    codes: list[int] = []

    def go():
        page = new_page()
        start.wait()
        codes.append(send(page).status_code)

    threads = [threading.Thread(target=go) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return codes


def test_a_hundred_wrong_tries_sent_at_once_get_at_most_five_password_checks(app, monkeypatch):
    make_owner(app)
    checked = count_password_checks(monkeypatch)
    guess = {"name": "Asha", "password": "guess 1"}
    codes = all_at_once(
        100, lambda: browser(app), lambda page: page.post("/api/signin", json=guess)
    )
    assert len(checked) <= 5
    assert codes.count(401) == len(checked) and codes.count(429) == 100 - len(checked)
    assert sign_in(app)[1].status_code == 429  # the right password waits too


def test_a_hundred_wrong_current_passwords_sent_at_once_get_at_most_five_checks(app, monkeypatch):
    owner = make_owner(app)
    token = owner.cookies.get(SESSION_COOKIE)
    checked = count_password_checks(monkeypatch)

    def same_session():
        page = browser(app)
        page.cookies.set(SESSION_COOKIE, token)
        return page

    wrong = {"current": "guess 1", "password": NEW_PASSWORD, "password_again": NEW_PASSWORD}
    codes = all_at_once(
        100, same_session, lambda page: page.put("/api/session/password", json=wrong)
    )
    assert len(checked) <= 5
    assert codes.count(403) == len(checked) and codes.count(429) == 100 - len(checked)


def test_wrong_current_passwords_wait_like_wrong_sign_ins_and_a_right_one_clears_them(app, clock):
    owner = make_owner(app)

    def change(current):
        return owner.put(
            "/api/session/password",
            json={"current": current, "password": NEW_PASSWORD, "password_again": NEW_PASSWORD},
        )

    not_right = "Your current password isn’t right, so nothing was changed."
    for _ in range(4):
        answer = change("wrong password 1")
        assert answer.status_code == 403 and answer.json()["detail"] == not_right
    fifth = change("wrong password 1")
    assert fifth.json()["detail"] == f"{not_right} Wait 30 seconds before trying again."
    waiting = change(OWNER_PASSWORD)  # even the right one waits
    assert waiting.status_code == 429
    assert waiting.json()["detail"] == "Too many wrong tries. Try again in 30 seconds."
    assert sign_in(app)[1].status_code == 429  # one count for the name, both ways in

    clock.now += 31
    assert change(OWNER_PASSWORD).status_code == 200
    for _ in range(4):  # the right password cleared the count: four free tries again
        assert sign_in(app, password="wrong password 1")[1].json()["detail"] == WRONG_SIGN_IN


def test_the_typed_names_of_wrong_tries_are_not_saved(app, tmp_path):
    make_owner(app)
    sign_in(app, name="my secret name", password="wrong password 1")
    found = [p for p in tmp_path.rglob("*") if p.is_file() and b"my secret name" in p.read_bytes()]
    assert found == []


# Sessions end ------------------------------------------------------------------------------


def test_a_session_ends_after_twelve_hours_without_use(app, clock):
    owner = make_owner(app)
    clock.now += SESSION_IDLE_S - 60
    assert owner.get("/api/session").status_code == 200  # used: the twelve hours start again
    clock.now += SESSION_IDLE_S - 60
    assert owner.get("/api/session").status_code == 200
    clock.now += SESSION_IDLE_S + 1
    ended = owner.get("/api/session")
    assert ended.status_code == 401 and ended.json() == {"detail": SIGN_IN_AGAIN}
    assert app.state.runtime.db._read("SELECT COUNT(*) FROM sessions")[0][0] == 0


def test_a_session_ends_after_seven_days_even_when_used(app, clock):
    owner = make_owner(app)
    started = clock.now
    while clock.now + 3600 - started <= SESSION_MAX_S:
        clock.now += 3600  # used every hour
        assert owner.get("/api/session").status_code == 200
    clock.now = started + SESSION_MAX_S + 1
    assert owner.get("/api/session").status_code == 401


def test_an_open_page_counts_as_use(app, clock):
    owner = make_owner(app)
    with owner.websocket_connect("/api/ws") as ws:
        assert ws.receive_json() == {"type": "hello"}
        clock.now += 3 * 3600  # three hours pass with the page open
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            [used] = app.state.runtime.db._read("SELECT last_used_at FROM sessions")
            if used[0] == clock.now:
                break
            time.sleep(0.2)
        assert used[0] == clock.now


def test_sign_out_ends_the_session_and_the_cookie(app):
    owner = make_owner(app)
    token = owner.cookies[SESSION_COOKIE]
    out = owner.post("/api/signout")
    assert out.status_code == 204 and SESSION_COOKIE not in owner.cookies
    stolen = browser(app)
    stolen.cookies.set(SESSION_COOKIE, token)  # the old cookie no longer works anywhere
    assert stolen.get("/api/subjects").status_code == 401
    actions = [e.action for e in app.state.runtime.db.audit_log()]
    assert actions[:2] == ["Sign out", "Sign in"]


def test_changing_your_password_needs_the_current_one_and_ends_your_other_sessions(app):
    owner = make_owner(app)
    laptop, _ = sign_in(app)
    wrong = owner.put(
        "/api/session/password",
        json={
            "current": "wrong password 1",
            "password": NEW_PASSWORD,
            "password_again": NEW_PASSWORD,
        },
    )
    assert wrong.status_code == 403 and "current password isn’t right" in wrong.text
    short = owner.put(
        "/api/session/password",
        json={"current": OWNER_PASSWORD, "password": "short", "password_again": "short"},
    )
    assert short.status_code == 422
    changed = owner.put(
        "/api/session/password",
        json={"current": OWNER_PASSWORD, "password": NEW_PASSWORD, "password_again": NEW_PASSWORD},
    )
    assert changed.status_code == 200
    assert owner.get("/api/session").status_code == 200  # the page that changed it stays
    assert laptop.get("/api/session").status_code == 401  # every other one ends at once
    assert sign_in(app)[1].status_code == 401
    assert sign_in(app, password=NEW_PASSWORD)[1].status_code == 200
    assert any(e.action == "Change password" for e in app.state.runtime.db.audit_log())


def test_an_ended_session_closes_the_events_connection_at_once(app):
    owner = make_owner(app)
    with owner.websocket_connect("/api/ws") as ws:
        assert ws.receive_json() == {"type": "hello"}
        started = time.monotonic()
        app.state.runtime.db.end_all_sessions()  # as a password reset or removal does
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                ws.receive_json()
        assert closed.value.code == SIGNED_OUT and time.monotonic() - started < 3


def test_an_ended_session_stops_open_live_video(app):
    owner = make_owner(app)
    runtime = app.state.runtime
    runtime.sources["CAM-01"] = SimpleNamespace(status="online", latest_jpeg=b"\xff\xd8frame")
    try:
        threading.Timer(0.5, runtime.db.end_all_sessions).start()
        started = time.monotonic()
        response = owner.get("/api/sources/CAM-01/stream")  # returns once the video has ended
        assert time.monotonic() - started < 4 and b"frame" in response.content
        assert owner.get("/api/sources/CAM-01/stream").status_code == 401
    finally:
        runtime.sources.pop("CAM-01")


def test_a_role_change_or_removal_ends_that_persons_sessions(app):
    owner = make_owner(app)
    db = app.state.runtime.db
    ben = db.add_account("Ben", hash_password(TEST_PASSWORD), "owner", "Asha")
    cara = db.add_account("Cara", hash_password(TEST_PASSWORD), "staff", "Asha")
    ben_page, _ = sign_in(app, "Ben", TEST_PASSWORD)
    cara_page, _ = sign_in(app, "Cara", TEST_PASSWORD)
    db.set_role(ben.id, "staff", "Asha")
    db.remove_account(cara.id, "Asha")
    assert ben_page.get("/api/session").status_code == 401
    assert cara_page.get("/api/session").status_code == 401
    assert owner.get("/api/session").status_code == 200
    log = [(e.action, e.outcome) for e in db.audit_log()[:2]]
    assert log == [("Remove account", "Cara · staff"), ("Change role", "Ben · owner → staff")]


def test_the_last_owner_cant_be_removed_or_made_staff(app):
    make_owner(app)
    db = app.state.runtime.db
    with pytest.raises(ValueError, match="only owner"):
        db.set_role(1, "staff", "Asha")
    with pytest.raises(ValueError, match="only owner"):
        db.remove_account(1, "Asha")


# The command-line reset ------------------------------------------------------------------


def config_for(tmp_path):
    config = tmp_path / "config.yaml"
    paths = settings_in(tmp_path).paths.model_dump(mode="json")
    config.write_text(yaml.safe_dump({"paths": paths}))
    return str(config)


def test_the_reset_command_sets_a_new_password_lifts_the_wait_and_ends_sessions(
    app, tmp_path, clock
):
    owner = make_owner(app)
    for _ in range(5):
        sign_in(app, password="wrong password 1")
    assert sign_in(app)[1].status_code == 429
    typed = f"{NEW_PASSWORD}\n{NEW_PASSWORD}\n"
    result = CliRunner().invoke(
        cli, ["accounts", "reset-password", "asha", "--config", config_for(tmp_path)], input=typed
    )
    assert result.exit_code == 0, result.output
    assert NEW_PASSWORD not in result.output  # asked for without showing it
    assert "The password of Asha was changed" in result.output
    assert owner.get("/api/session").status_code == 401
    assert sign_in(app, password=NEW_PASSWORD)[1].status_code == 200  # no wait any more
    entry = next(e for e in app.state.runtime.db.audit_log() if e.action == "Reset password")
    assert (entry.operator, entry.outcome) == ("(command line)", "Asha")


def test_the_reset_command_refuses_an_unknown_name_or_a_short_password(app, tmp_path):
    make_owner(app)
    config = config_for(tmp_path)
    unknown = CliRunner().invoke(cli, ["accounts", "reset-password", "Nobody", "--config", config])
    assert unknown.exit_code == 1 and "There is no account called Nobody." in unknown.output
    short = CliRunner().invoke(
        cli, ["accounts", "reset-password", "Asha", "--config", config], input="short\nshort\n"
    )
    assert short.exit_code == 1 and "Nothing was changed." in short.output
    assert sign_in(app)[1].status_code == 200


# Refused by default ----------------------------------------------------------------------


def every_route(app):
    """(method, path) of every address the server has, with values filled in."""
    from fastapi.routing import APIRoute, APIWebSocketRoute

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

    found = [(m, r.path) for r in app.router.routes if hasattr(r, "methods") for m in r.methods]
    for module in (accounts, system, subjects, recordings, live, alerts, events, backups):
        for route in module.router.routes:
            if isinstance(route, APIWebSocketRoute):
                found.append(("WEBSOCKET", "/api" + route.path))
            elif isinstance(route, APIRoute):
                found += [(m, "/api" + route.path) for m in route.methods]
    filled = []
    for method, path in found:
        for name in ("subject_id", "alert_id", "recording_id", "source_id", "scan_id", "photo_id"):
            path = path.replace("{" + name + "}", "X-1")
        while "{" in path:
            path = path[: path.index("{")] + "x" + path[path.index("}") + 1 :]
        filled.append((method, path))
    return sorted(set(filled))


def test_every_address_but_the_sign_in_ones_refuses_someone_not_signed_in(app):
    stranger = browser(app)
    routes = every_route(app)
    assert len(routes) > 50 and ("GET", "/docs") in routes and ("WEBSOCKET", "/api/ws") in routes
    let_through = []
    for method, path in routes:
        if method == "WEBSOCKET":
            with pytest.raises(WebSocketDisconnect) as refused, stranger.websocket_connect(path):
                pass
            assert refused.value.code == SIGNED_OUT
            continue
        answer = stranger.request(method, path)
        if answer.status_code != 401:
            let_through.append((method, path))
        elif method != "HEAD":
            assert answer.json() == {"detail": SIGN_IN_AGAIN}
    assert sorted(let_through) == [
        ("GET", "/api/health"),
        ("GET", "/api/signin/state"),
        ("POST", "/api/setup"),
        ("POST", "/api/signin"),
    ]


def test_a_made_up_address_is_refused_too(app):
    assert browser(app).get("/api/not-a-real-address").status_code == 401
    assert browser(app).get("/docs").status_code == 401


def test_the_sign_in_screen_learns_nothing_about_people_or_cameras(app):
    make_owner(app)
    app.state.runtime.db.add_subject(
        "SUB-0001", "Bina Maharjan", "Asha", 0.7, [], consent_by="Asha"
    )
    app.state.runtime.db.add_camera("network", "Front door", "Asha")
    stranger = browser(app)
    seen = stranger.get("/api/signin/state").text + stranger.get("/api/health").text
    assert "Bina" not in seen and "Front door" not in seen and "Asha" not in seen


def test_changes_and_event_connections_from_another_website_are_refused(app):
    owner = make_owner(app)
    evil = {"origin": "https://evil.example"}
    refused = owner.post("/api/signout", headers=evil)
    assert refused.status_code == 403 and refused.json() == {"detail": OTHER_WEBSITE}
    cross = owner.post("/api/signout", headers={"sec-fetch-site": "cross-site"})
    assert cross.status_code == 403
    signin = browser(app).post(
        "/api/signin", json={"name": "Asha", "password": OWNER_PASSWORD}, headers=evil
    )
    assert signin.status_code == 403
    with (
        pytest.raises(WebSocketDisconnect) as closed,
        owner.websocket_connect("/api/ws", headers=evil),
    ):
        pass
    assert closed.value.code == 1008
    # An origin that only matches the address asked for is not enough any more.
    own_name = {"host": "127.0.0.1:9999", "origin": "http://127.0.0.1:9999"}
    assert owner.post("/api/signout", headers=own_name).json() == {"detail": OTHER_WEBSITE}
    # The app's own page, opened from the Vite dev server or from the API's own address.
    for origin in ("http://localhost:5173", "http://127.0.0.1:8000", "http://localhost:8000"):
        assert owner.get("/api/session", headers={"origin": origin}).status_code == 200
    # `make frontend`: Vite passes requests on keeping its own address as the Host.
    vite = {"host": "localhost:5173", "origin": "http://localhost:5173"}
    assert owner.post("/api/signout", headers=vite).status_code == 204


def test_a_website_pointed_at_this_computer_is_refused_on_every_address(app):
    """DNS rebinding: evil.example made to point at 127.0.0.1. The browser then sends
    Host and Origin both naming evil.example, which agree with each other."""
    owner = make_owner(app)  # signed in, to show a session doesn't help
    rebound = {"host": "evil.example:8000", "origin": "http://evil.example:8000"}
    routes = every_route(app)
    assert ("POST", "/api/setup") in routes and ("POST", "/api/signin") in routes
    for method, path in routes:
        if method == "WEBSOCKET":
            with (
                pytest.raises(WebSocketDisconnect) as refused,
                owner.websocket_connect(path, headers=rebound),
            ):
                pass
            assert refused.value.code == 1008, path
            continue
        answer = owner.request(method, path, headers=rebound)
        assert answer.status_code == 403, (method, path)
        if method != "HEAD":
            assert answer.json() == {"detail": OTHER_ADDRESS}, (method, path)
    # Without an Origin too (a plain link or picture), and for every other kind of name.
    for host in ("evil.example", "localhost.evil.example", "127.0.0.1.nip.io", "[::2]:8000", ""):
        assert owner.get("/api/session", headers={"host": host}).status_code == 403, host
    for host in ("localhost", "localhost:5173", "127.0.0.1:8000", "[::1]:8000", "LOCALHOST:1"):
        assert owner.get("/api/session", headers={"host": host}).status_code == 200, host


def test_the_operator_header_is_gone_the_name_comes_from_the_session(app):
    owner = make_owner(app)
    stranger = browser(app)
    assert stranger.get("/api/subjects", headers={"X-Operator": "Asha"}).status_code == 401
    owner.post("/api/subjects/SUB-9/consent", headers={"X-Operator": "Mallory"})
    owner.post("/api/signout", headers={"X-Operator": "Mallory"})
    assert all(e.operator != "Mallory" for e in app.state.runtime.db.audit_log())


# The upgrade -----------------------------------------------------------------------------


def all_rows(path) -> dict[str, list[tuple]]:
    with sqlite3.connect(path) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {
            n: conn.execute(f"SELECT * FROM {n} ORDER BY rowid").fetchall()  # noqa: S608
            for n in names
            if not n.startswith("sqlite_")
        }


def test_a_real_version_8_database_is_upgraded_with_nothing_lost(tmp_path):
    from test_alert_hours import make_current_release_database

    path = tmp_path / "data" / "spyder.db"
    path.parent.mkdir()
    make_current_release_database(path, tmp_path)
    old = Database(path, upgrades=UPGRADES[:6])  # the release before accounts: version 8
    with old._conn:  # as version 8 saved it (today's add_camera writes later columns)
        old._conn.execute(
            "INSERT INTO cameras (id, name, kind, added_by, added_at)"
            " VALUES ('CAM-02', 'Front door', 'network', 'op.anna', '2026-12-01T09:00:00')"
        )
    old.log("op.anna", "Add source", "CAM-02", "Front door")
    old.close()
    assert version_of(path) == 8
    before = all_rows(path)

    db = Database(path, upgrades=UPGRADES[:7])  # version 9: accounts (later steps: their own)
    assert version_of(path) == 9 and db.upgrade_copy is not None
    after = all_rows(path)
    assert {n: rows for n, rows in after.items() if n in before} == before
    assert {n: after[n] for n in after if n not in before} == {
        "accounts": [],
        "sessions": [],
        "sign_in_waits": [],
    }
    assert db.count_accounts() == 0  # the first visit asks for the owner
    db.close()


# Passwords are nowhere -------------------------------------------------------------------


def test_no_password_is_ever_saved_logged_or_sent_back(app, tmp_path, caplog):
    caplog.set_level("DEBUG")
    answers = []

    def keep(response):
        answers.append(response.text + str(response.headers))
        return response

    owner = browser(app)
    body = {"name": "Asha", "password": OWNER_PASSWORD, "password_again": "different words"}
    keep(owner.post("/api/setup", json=body))
    keep(owner.post("/api/setup", json={"name": "Asha", "password": OWNER_PASSWORD}))
    keep(owner.post("/api/setup", json={"name": "Asha", "password": 12345678901}))
    owner = make_owner(app)
    for password in ("wrong password 1", OWNER_PASSWORD, TEST_PASSWORD):
        keep(sign_in(app, password=password)[1])
        keep(sign_in(app, name=password, password=password)[1])
    keep(owner.post("/api/signin", json={"name": "Asha"}))
    keep(owner.post("/api/signin", json={"name": "Asha", "password": ["wrong password 1"]}))
    keep(
        owner.put(
            "/api/session/password",
            json={"current": OWNER_PASSWORD, "password": NEW_PASSWORD, "password_again": "x"},
        )
    )
    keep(
        owner.put(
            "/api/session/password",
            json={
                "current": OWNER_PASSWORD,
                "password": NEW_PASSWORD,
                "password_again": NEW_PASSWORD,
            },
        )
    )
    keep(owner.get("/api/session"))
    keep(owner.get("/api/audit"))
    result = CliRunner().invoke(
        cli,
        ["accounts", "reset-password", "Asha", "--config", config_for(tmp_path)],
        input=f"{TEST_PASSWORD}\n{TEST_PASSWORD}\n",
    )
    assert result.exit_code == 0

    for text in [*answers, caplog.text, result.output]:
        assert not any(p in text for p in ALL_PASSWORDS), text
    holders = [
        p
        for p in tmp_path.rglob("*")
        if p.is_file() and any(w.encode() in p.read_bytes() for w in ALL_PASSWORDS)
    ]
    assert holders == []
