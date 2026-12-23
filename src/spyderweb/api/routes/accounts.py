"""Signing in and out, the first owner account, and your own password."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from spyderweb.accounts import (
    NAME_MAX,
    PASSWORD_MAX,
    SESSION_COOKIE,
    SESSION_MAX_S,
    WRONG_SIGN_IN,
    Account,
    AccountError,
    check_new_password,
    check_role,
    check_unknown_name,
    clean_name,
    hash_password,
    new_session_token,
    now,
    password_matches,
    token_hash,
    wait_words,
)
from spyderweb.api.auth import staff_too
from spyderweb.api.deps import account, runtime
from spyderweb.api.runtime import Runtime
from spyderweb.models import RECOGNIZERS

router = APIRouter(tags=["accounts"])

NO_ACCOUNT = "(no account)"  # who a failed sign-in is logged under when the name isn't known


class Credentials(BaseModel):
    name: str
    password: str


class FirstOwner(BaseModel):
    name: str
    password: str
    password_again: str


class NewPassword(BaseModel):
    current: str
    password: str
    password_again: str


def account_payload(a: Account) -> dict:
    return {"id": a.id, "name": a.name, "role": a.role}


def start_session(rt: Runtime, response: Response, signed_in: Account) -> None:
    """A new random session in a cookie the page's scripts can't read, sent only to
    SightTrack itself. The database keeps only its hash."""
    token = new_session_token()
    rt.db.start_session(signed_in.id, token_hash(token), now())
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_MAX_S,
        httponly=True,
        samesite="strict",
        path="/",
    )


def check_two_passwords(password: str, again: str) -> None:
    if password != again:
        raise AccountError("The two passwords are different. Type the same password twice.")
    check_new_password(password)


@router.get("/signin/state")
def sign_in_state(rt: Runtime = Depends(runtime)) -> dict:
    """What the sign-in screen needs before anyone is signed in. Nothing about people,
    cameras or accounts beyond whether the first owner still has to be made."""
    settings = rt.settings
    models_dir = settings.paths.resolve(settings.paths.models_dir)
    model = RECOGNIZERS.get(settings.recognition.model)
    return {
        "owner_needed": rt.db.count_accounts() == 0,
        "models_installed": bool(model and model.path(models_dir).exists()),
    }


@router.post("/setup", status_code=201)
def create_owner(body: FirstOwner, response: Response, rt: Runtime = Depends(runtime)) -> dict:
    """The first account, the owner. Works only while there are no accounts."""
    try:
        name = clean_name(body.name)
        check_two_passwords(body.password, body.password_again)
        owner = rt.db.create_first_owner(name, hash_password(body.password))
    except AccountError as error:
        status = 409 if "already has an owner" in str(error) else 422
        raise HTTPException(status, str(error)) from None
    start_session(rt, response, owner)
    rt.db.log(owner.name, "Sign in", "—", "")
    return account_payload(owner)


@router.post("/signin")
def sign_in(body: Credentials, response: Response, rt: Runtime = Depends(runtime)) -> dict:
    """A wrong name and a wrong password get the same answer after the same time. After a
    few wrong tries the name waits, longer each time, at most 5 minutes."""
    name = " ".join(body.name.split())[: NAME_MAX * 2]
    password = body.password[: PASSWORD_MAX + 1]
    wait, new_wait = rt.db.take_sign_in_try(name, now())  # counted before the check
    if wait > 0:
        raise HTTPException(
            429, f"Too many wrong tries with this name. Try again in {wait_words(wait)}."
        )
    found = rt.db.find_account(name) if name else None
    if found is None:
        check_unknown_name(password)  # takes as long as checking a real password
        matched = False
    else:
        matched = password_matches(password, found[1])
    if not matched:
        rt.db.log(
            found[0].name if found else NO_ACCOUNT,
            "Sign in failed",
            "—",
            "Wrong password" if found else "No account with the name typed",
        )
        message = WRONG_SIGN_IN
        if new_wait:
            message += f" Wait {wait_words(new_wait)} before trying this name again."
        raise HTTPException(401, message)
    signed_in = found[0]
    rt.db.clear_wrong_tries(name)
    start_session(rt, response, signed_in)
    rt.db.log(signed_in.name, "Sign in", "—", "")
    return account_payload(signed_in)


@router.post("/signout", status_code=204)
@staff_too
def sign_out(request: Request, response: Response, rt: Runtime = Depends(runtime)) -> None:
    rt.db.end_session(request.state.session)
    rt.end_session_searches(request.state.session)  # its search photos go too
    rt.db.log(request.state.account.name, "Sign out", "—", "")
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")


@router.get("/session")
@staff_too
def who_am_i(me: Account = Depends(account)) -> dict:
    return account_payload(me)


@router.put("/session/password")
@staff_too
def change_own_password(
    body: NewPassword,
    request: Request,
    rt: Runtime = Depends(runtime),
    me: Account = Depends(account),
) -> dict:
    """Change your own password after giving the current one. Your other sessions end.
    Wrong current passwords count towards the same wait as wrong tries to sign in with
    this name, so a left-open session can't be used to guess the password."""
    wait, new_wait = rt.db.take_sign_in_try(me.name, now())  # counted before the check
    if wait > 0:
        raise HTTPException(429, f"Too many wrong tries. Try again in {wait_words(wait)}.")
    found = rt.db.find_account(me.name)
    if found is None or not password_matches(body.current[: PASSWORD_MAX + 1], found[1]):
        message = "Your current password isn’t right, so nothing was changed."
        if new_wait:
            message += f" Wait {wait_words(new_wait)} before trying again."
        raise HTTPException(403, message)
    rt.db.clear_wrong_tries(me.name)
    try:
        check_two_passwords(body.password, body.password_again)
    except AccountError as error:
        raise HTTPException(422, str(error)) from None
    rt.db.set_password(
        me.id, hash_password(body.password), me.name, keep_session=request.state.session
    )
    return account_payload(me)


# People who can sign in (owners only) ------------------------------------------------


class NewAccount(BaseModel):
    name: str
    password: str
    password_again: str
    role: str


class RoleChange(BaseModel):
    role: str


class PasswordSet(BaseModel):
    password: str
    password_again: str


def account_details(a: Account) -> dict:
    return {
        **account_payload(a),
        "created_at": a.created_at,
        "created_by": a.created_by,
        "password_changed_at": a.password_changed_at,
    }


def _refused(error: AccountError) -> HTTPException:
    text = str(error)
    status = 409 if "only owner" in text or "already an account" in text else 422
    return HTTPException(status, text)


GONE = "There is no such account. Someone may have removed it."


def _changing(rt: Runtime, account_id: int) -> Account:
    found = rt.db.get_account(account_id)
    if found is None:
        raise HTTPException(404, GONE)
    return found


@router.get("/accounts")
def list_accounts(rt: Runtime = Depends(runtime)) -> list[dict]:
    return [account_details(a) for a in rt.db.list_accounts()]


@router.post("/accounts", status_code=201)
def add_account(
    body: NewAccount, rt: Runtime = Depends(runtime), me: Account = Depends(account)
) -> dict:
    try:
        name = clean_name(body.name)
        role = check_role(body.role)
        check_two_passwords(body.password, body.password_again)
        added = rt.db.add_account(name, hash_password(body.password), role, me.name)
    except AccountError as error:
        raise _refused(error) from None
    return account_details(added)


@router.patch("/accounts/{account_id}/role")
def change_role(
    account_id: int,
    body: RoleChange,
    rt: Runtime = Depends(runtime),
    me: Account = Depends(account),
) -> dict:
    """Their open pages end at once, so they see what the new role may do."""
    _changing(rt, account_id)
    try:
        changed = rt.db.set_role(account_id, check_role(body.role), me.name)
    except AccountError as error:
        raise _refused(error) from None
    except KeyError:
        raise HTTPException(404, GONE) from None
    return account_details(changed)


@router.put("/accounts/{account_id}/password")
def set_password(
    account_id: int,
    body: PasswordSet,
    request: Request,
    rt: Runtime = Depends(runtime),
    me: Account = Depends(account),
) -> dict:
    """An owner sets a new password for someone (for a forgotten one). Their sessions end."""
    _changing(rt, account_id)
    try:
        check_two_passwords(body.password, body.password_again)
    except AccountError as error:
        raise _refused(error) from None
    keep = request.state.session if account_id == me.id else None
    try:
        changed = rt.db.set_password(
            account_id, hash_password(body.password), me.name, "Reset password", keep_session=keep
        )
    except KeyError:  # removed while the password was being prepared
        raise HTTPException(404, GONE) from None
    return account_details(changed)


@router.delete("/accounts/{account_id}", status_code=204)
def remove_account(
    account_id: int, rt: Runtime = Depends(runtime), me: Account = Depends(account)
) -> None:
    _changing(rt, account_id)
    try:
        rt.db.remove_account(account_id, me.name)
    except AccountError as error:
        raise _refused(error) from None
    except KeyError:
        raise HTTPException(404, GONE) from None
