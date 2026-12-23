"""Accounts: passwords, sessions and the rules for signing in.

Passwords are kept only as a salted scrypt hash (Python's hashlib.scrypt). Sessions are
random tokens (secrets) given to the browser in a cookie; only a hash of each is saved, so a
copy of the database can't be used to sign in. Nothing here ever logs, returns or raises a
password.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass

ROLES = ("owner", "staff")
NAME_MAX = 40
PASSWORD_MIN = 10
PASSWORD_MAX = 200  # long enough for any passphrase; stops a huge one from tying up scrypt

# scrypt cost: about a tenth of a second and 32 MiB per check on a laptop.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1
SALT_BYTES = 16

SESSION_COOKIE = "sighttrack_session"
SESSION_IDLE_S = 12 * 3600  # ends after 12 hours without use (an open page counts as use)
SESSION_MAX_S = 7 * 24 * 3600  # and after 7 days whatever happens
SESSION_TOUCH_S = 60  # "last used" is saved at most once a minute

# After this many wrong tries a name waits, longer each time, never for good.
FREE_TRIES = 5
FIRST_WAIT_S = 30
LONGEST_WAIT_S = 300

WRONG_SIGN_IN = "That name and password don’t match an account."


class AccountError(ValueError):
    """A request about accounts that can't be done. The message is for people."""


@dataclass(frozen=True)
class Account:
    id: int
    name: str
    role: str
    created_at: str
    created_by: str
    password_changed_at: str


def name_key(name: str) -> str:
    """How names are compared: "Asha" and " asha " are the same account."""
    return " ".join(name.split()).casefold()


def clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise AccountError("Type a name.")
    if len(cleaned) > NAME_MAX:
        raise AccountError(f"Use a name of at most {NAME_MAX} characters.")
    return cleaned


def check_new_password(password: str) -> None:
    if len(password) < PASSWORD_MIN:
        raise AccountError(f"Use a password of at least {PASSWORD_MIN} characters.")
    if len(password) > PASSWORD_MAX:
        raise AccountError(f"Use a password of at most {PASSWORD_MAX} characters.")


def check_role(role: str) -> str:
    if role not in ROLES:
        raise AccountError("Choose owner or staff.")
    return role


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * r * n + 2**20, dklen=32
    )


def hash_password(password: str) -> str:
    """ "scrypt$n$r$p$salt$hash": the settings travel with the hash, so they can change later."""
    salt = secrets.token_bytes(SALT_BYTES)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    b64 = base64.b64encode
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${b64(salt).decode()}${b64(digest).decode()}"


def password_matches(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = _scrypt(password[:PASSWORD_MAX], base64.b64decode(salt), int(n), int(r), int(p))
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


_unknown_name_hash: str | None = None


def check_unknown_name(password: str) -> None:
    """Spend the same time as a real check, so a wrong name can't be told from a wrong
    password by how long the answer takes."""
    global _unknown_name_hash
    if _unknown_name_hash is None:
        _unknown_name_hash = hash_password(secrets.token_urlsafe(16))
    password_matches(password, _unknown_name_hash)


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def wait_after(failures: int) -> float:
    """Seconds a name waits after `failures` wrong tries in a row: none for the first few,
    then 30 seconds, doubling each time, at most 5 minutes."""
    if failures < FREE_TRIES:
        return 0.0
    return float(min(FIRST_WAIT_S * 2 ** (failures - FREE_TRIES), LONGEST_WAIT_S))


def wait_words(seconds: float) -> str:
    seconds = max(1, round(seconds))
    if seconds < 60:
        return f"{seconds} seconds" if seconds != 1 else "1 second"
    minutes = -(-seconds // 60)
    return f"{minutes} minutes" if minutes != 1 else "1 minute"


def now() -> float:
    return time.time()
