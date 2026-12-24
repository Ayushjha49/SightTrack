"""Two roles: owners may do everything, staff the daily work (Stage 4, part 3)."""

from __future__ import annotations

import threading

import pytest
from starlette.websockets import WebSocketDisconnect

from spyderweb.api.app import create_app
from spyderweb.api.auth import ONLY_OWNERS
from test_accounts import every_route
from test_api import TEST_PASSWORD, LocalClient, another, settings_in, signed_in

# What staff may use, written out here on purpose: a route that changes role shows up as a
# failing test, not as a quiet change.
STAFF_ROUTES = {
    ("POST", "/api/signout"),
    ("GET", "/api/session"),
    ("PUT", "/api/session/password"),
    ("GET", "/api/system"),
    ("GET", "/api/alerts"),
    ("GET", "/api/alerts/X-1"),
    ("GET", "/api/alerts/X-1/x.jpg"),
    ("POST", "/api/alerts/X-1/decision"),
    ("POST", "/api/alerts/X-1/undo"),
    ("POST", "/api/alerts/X-1/report"),
    ("WEBSOCKET", "/api/ws"),
    ("GET", "/api/sources"),
    ("GET", "/api/sources/X-1/snapshot.jpg"),
    ("GET", "/api/sources/X-1/stream"),
    ("POST", "/api/sources/X-1/reconnect"),
    ("GET", "/api/quickscans"),
    ("POST", "/api/quickscans"),
    ("GET", "/api/quickscans/x/photo"),
    ("GET", "/api/quickscans/x/face.jpg"),
    ("DELETE", "/api/quickscans/x"),
    ("POST", "/api/photo-searches"),  # searching with a photo: staff too
    ("POST", "/api/photo-searches/x/face"),
    ("GET", "/api/photo-searches/x/photo"),
    ("DELETE", "/api/photo-searches/x"),
    ("DELETE", "/api/photo-searches/uploads/x"),
    ("GET", "/api/recordings"),
    ("POST", "/api/scans"),
    ("GET", "/api/scans/X-1"),
    ("GET", "/api/scans/X-1/candidates/x/face.jpg"),
    ("GET", "/api/subjects"),
    ("GET", "/api/subjects/X-1"),
    ("GET", "/api/subjects/X-1/photo"),
    ("GET", "/api/subjects/X-1/face.jpg"),
    ("GET", "/api/subjects/X-1/photos/X-1"),
}
PUBLIC = {
    ("GET", "/api/health"),
    ("GET", "/api/signin/state"),
    ("POST", "/api/setup"),
    ("POST", "/api/signin"),
}


@pytest.fixture
def owner(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        yield signed_in(c, "Asha", "owner")


@pytest.fixture
def staff(owner):
    return another(owner, "Ben", "staff")


def use(page, method, path):
    if method == "WEBSOCKET":
        try:
            with page.websocket_connect(path) as ws:
                ws.receive_json()
            return 101
        except WebSocketDisconnect as closed:
            return closed.code
    if path == "/api/sources/X-1/stream":
        return page.get("/api/sources/X-1/snapshot.jpg").status_code  # same rule, no stream
    return page.request(method, path).status_code


def test_staff_cant_use_any_owner_route_and_can_use_their_own(owner, staff):
    routes = [r for r in every_route(owner.app) if r not in PUBLIC]
    assert set(routes) >= STAFF_ROUTES
    for method, path in routes:
        if (method, path) == ("POST", "/api/signout"):
            continue  # would end the session the rest of the test uses
        code = use(staff, method, path)
        if (method, path) in STAFF_ROUTES:
            assert code not in (401, 403, 1008), (method, path, code)
        else:
            assert code == 403, (method, path, code)
            if method not in ("HEAD", "WEBSOCKET"):
                assert staff.request(method, path).json() == {"detail": ONLY_OWNERS}


def test_owners_may_use_every_route(owner):
    for method, path in every_route(owner.app):
        if (method, path) in {("POST", "/api/signout"), ("GET", "/api/sources/X-1/stream")}:
            continue
        assert use(owner, method, path) not in (401, 403, 1008), (method, path)


def test_the_api_docs_are_for_owners(owner, staff):
    assert owner.get("/docs").status_code == 200
    assert owner.get("/openapi.json").status_code == 200
    assert staff.get("/docs").status_code == 403
    assert staff.get("/openapi.json").status_code == 403


def test_staff_do_the_daily_work(owner, staff):
    rt = owner.app.state.runtime
    from test_answers import add_sighting

    add_sighting(rt.db, rt.evidence_root)
    answered = staff.post(
        "/api/alerts/ALT-0001/decision", json={"status": "confirmed", "revision": 0}
    )
    assert answered.status_code == 200 and answered.json()["answered_by"] == "Ben"
    assert staff.post("/api/alerts/ALT-0001/undo", json={"revision": 1}).status_code == 200
    assert staff.post("/api/alerts/ALT-0001/report").status_code == 204
    assert staff.get("/api/subjects").status_code == 200
    assert staff.get("/api/audit").status_code == 403  # the activity log is the owner's


# People who can sign in -------------------------------------------------------------------


def new_account(page, name="Cara", role="staff", password=TEST_PASSWORD, again=None):
    body = {"name": name, "role": role, "password": password, "password_again": again or password}
    return page.post("/api/accounts", json=body)


def test_an_owner_adds_lists_and_removes_accounts(owner):
    assert new_account(owner, password="short").json()["detail"].startswith("Use a password")
    assert "different" in new_account(owner, again="something else").text
    assert new_account(owner, role="admin").json()["detail"] == "Choose owner or staff."
    added = new_account(owner)
    assert added.status_code == 201 and added.json()["role"] == "staff"
    assert new_account(owner, name=" cara ").status_code == 409  # names are unique

    listed = owner.get("/api/accounts").json()
    assert [a["name"] for a in listed] == ["Asha", "Cara"]
    assert all(
        set(a) == {"id", "name", "role", "created_at", "created_by", "password_changed_at"}
        for a in listed
    )
    assert "scrypt" not in owner.get("/api/accounts").text
    assert listed[1]["created_by"] == "Asha"

    cara = LocalClient(owner.app)
    cara.post("/api/signin", json={"name": "Cara", "password": TEST_PASSWORD})
    assert cara.get("/api/session").status_code == 200
    assert owner.delete(f"/api/accounts/{added.json()['id']}").status_code == 204
    assert cara.get("/api/session").status_code == 401  # ends at once
    assert owner.delete(f"/api/accounts/{added.json()['id']}").status_code == 404


def test_a_role_change_ends_their_open_pages_so_they_see_the_new_role(owner, staff):
    ben = next(a for a in owner.get("/api/accounts").json() if a["name"] == "Ben")
    with staff.websocket_connect("/api/ws") as ws:
        ws.receive_json()
        changed = owner.patch(f"/api/accounts/{ben['id']}/role", json={"role": "owner"})
        assert changed.status_code == 200 and changed.json()["role"] == "owner"
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                ws.receive_json()
        assert closed.value.code == 4401
    assert staff.get("/api/session").status_code == 401
    log = owner.get("/api/audit").json()[0]
    assert (log["operator"], log["action"], log["outcome"]) == (
        "Asha",
        "Change role",
        "Ben · staff → owner",
    )


def test_an_owner_sets_a_new_password_for_someone(owner, staff):
    ben = next(a for a in owner.get("/api/accounts").json() if a["name"] == "Ben")
    url = f"/api/accounts/{ben['id']}/password"
    new = "Ben's new password"
    assert owner.put(url, json={"password": new, "password_again": "x"}).status_code == 422
    assert owner.put(url, json={"password": new, "password_again": new}).status_code == 200
    assert staff.get("/api/session").status_code == 401
    page = LocalClient(owner.app)
    assert page.post("/api/signin", json={"name": "Ben", "password": new}).status_code == 200
    entry = owner.get("/api/audit").json()[1]
    assert (entry["operator"], entry["action"], entry["outcome"]) == (
        "Asha",
        "Reset password",
        "Ben",
    )
    me = next(a for a in owner.get("/api/accounts").json() if a["name"] == "Asha")
    own = f"/api/accounts/{me['id']}/password"
    assert owner.put(own, json={"password": new, "password_again": new}).status_code == 200
    assert owner.get("/api/session").status_code == 200  # setting your own keeps this page


def test_everyone_changes_their_own_password_after_giving_the_current_one(staff):
    body = {
        "current": TEST_PASSWORD,
        "password": "Ben's own password",
        "password_again": "Ben's own password",
    }
    assert (
        staff.put("/api/session/password", json={**body, "current": "a guess at it"}).status_code
        == 403
    )
    assert staff.put("/api/session/password", json=body).status_code == 200
    assert staff.get("/api/session").status_code == 200


def test_the_last_owner_cant_be_removed_or_made_staff(owner):
    me = owner.get("/api/session").json()
    demoted = owner.patch(f"/api/accounts/{me['id']}/role", json={"role": "staff"})
    assert demoted.status_code == 409 and "only owner" in demoted.json()["detail"]
    assert owner.delete(f"/api/accounts/{me['id']}").status_code == 409
    assert owner.get("/api/session").json()["role"] == "owner"


@pytest.mark.parametrize("how", ["made staff", "removed"])
def test_two_owners_changing_each_other_at_once_leave_one_owner(owner, how):
    cara = another(owner, "Cara", "owner")
    ids = {a["name"]: a["id"] for a in owner.get("/api/accounts").json()}
    start = threading.Barrier(2)
    codes: list[int] = []

    def go(page, other):
        start.wait()
        if how == "made staff":
            response = page.patch(f"/api/accounts/{ids[other]}/role", json={"role": "staff"})
        else:
            response = page.delete(f"/api/accounts/{ids[other]}")
        codes.append(response.status_code)

    threads = [
        threading.Thread(target=go, args=(owner, "Cara")),
        threading.Thread(target=go, args=(cara, "Asha")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) in ([200, 401], [200, 409], [204, 401], [204, 409])
    owners = [a for a in owner.app.state.runtime.db.list_accounts() if a.role == "owner"]
    assert len(owners) == 1


def test_old_log_entries_keep_the_names_of_removed_accounts(owner, staff):
    rt = owner.app.state.runtime
    from test_answers import add_sighting

    add_sighting(rt.db, rt.evidence_root)
    staff.post("/api/alerts/ALT-0001/decision", json={"status": "rejected", "revision": 0})
    ben = next(a for a in owner.get("/api/accounts").json() if a["name"] == "Ben")
    owner.delete(f"/api/accounts/{ben['id']}")
    log = owner.get("/api/audit").json()
    assert any(e["operator"] == "Ben" and e["action"] == "Reject" for e in log)
    assert log[0]["action"] == "Remove account" and log[0]["outcome"] == "Ben · staff"
    assert owner.get("/api/alerts/ALT-0001").json()["answered_by"] == "Ben"


def test_staff_may_try_a_dropped_camera_again_but_not_start_a_stopped_one(owner, staff):
    from types import SimpleNamespace

    rt = owner.app.state.runtime
    started = []
    rt.reconnect_source = lambda source_id: started.append(source_id) or rt.sources[source_id]
    rt.source_payload = lambda state: {"id": state.id}
    rt.sources["CAM-01"] = SimpleNamespace(id="CAM-01", name="Gate", kind="network", off="")
    rt.sources["CAM-02"] = SimpleNamespace(id="CAM-02", name="Desk", kind="live", off="Off.")
    try:
        assert staff.post("/api/sources/CAM-01/reconnect").status_code == 200
        refused = staff.post("/api/sources/CAM-02/reconnect")
        assert refused.status_code == 403
        assert refused.json()["detail"] == "This camera is off. Only an owner can turn it on."
        assert owner.post("/api/sources/CAM-02/reconnect").status_code == 200
        assert started == ["CAM-01", "CAM-02"]
    finally:
        rt.sources.clear()
