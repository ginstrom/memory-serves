"""Passwords, API tokens, roles and privileges, and edit attribution (contract C4, design 5.2.3).

Replaces 2.1.3's ``permissions.py``, the password and login parts of ``admin.py``,
``legacy.make_hash`` and ``api.Api.getuser``. No web framework here: steps 05 and 07 map
``Unauthenticated`` and ``Forbidden`` to responses, and rehash a password on login when
``verify_password`` asks for it.
"""

import base64
import binascii
import hashlib
import hmac
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from datetime import timedelta

from memoryserves.model import ROLES, User

__all__ = [
    "PRIVILEGES",
    "ROLES",
    "Forbidden",
    "TokenStore",
    "Unauthenticated",
    "attribute_user",
    "authenticate",
    "credential_stamp",
    "default_privileges",
    "has_priv",
    "hash_password",
    "role_for",
    "verify_password",
]

PRIVILEGES = (
    "site_admin", "tm_create", "tm_read", "tm_update", "tm_delete",
    "rec_create", "rec_read", "rec_update", "rec_delete",
)  # fmt: skip

# New-install defaults (Q2). 2.1.3 granted every role every privilege.
_DEFAULT_GRANTS = {
    "admin": frozenset(PRIVILEGES),
    "user": frozenset(PRIVILEGES) - {"site_admin", "tm_delete"},
    "guest": frozenset({"tm_read", "rec_read"}),
    "anon": frozenset({"tm_read", "rec_read", "rec_create", "rec_update"}),
}

# scrypt parameters of every new hash: scrypt$32768$8$1$<salt b64>$<key b64>.
_SCRYPT_N = 32768
_SCRYPT_R = 8
_SCRYPT_P = 1
_SALT_BYTES = 16
_KEY_BYTES = 32
_MAXMEM = 64 * 1024 * 1024  # n=2^15, r=8 needs 32 MiB; hashlib's default limit is too small.
# Stored parameters outside these bounds are treated as malformed rather than computed, so a
# corrupt row can't make a login allocate gigabytes or run for minutes.
_MAX_R = 32
_MAX_P = 16
_MIN_KEY_BYTES = 16  # a truncated key must not verify
_MAX_KEY_BYTES = 64

_TOKEN_BYTES = 32  # 256 bits


class Unauthenticated(Exception):
    """The request needs a valid login (API 401)."""


class Forbidden(Exception):
    """The caller's role lacks ``priv`` (API 403; the message names the privilege)."""

    def __init__(self, priv: str):
        super().__init__(f"Not authorized for privilege {priv}")
        self.priv = priv


def default_privileges() -> dict[str, dict[str, bool]]:
    """The new-install privileges, a fresh dict each call. Used only when the store has none."""
    return {role: {priv: priv in _DEFAULT_GRANTS[role] for priv in PRIVILEGES} for role in ROLES}


# ------------------------------------------------------------------------ passwords


def _scrypt(pw_bytes: bytes, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    return hashlib.scrypt(pw_bytes, salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=_MAXMEM)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_password(pw: str) -> str:
    """A new salted scrypt hash. ``ValueError`` if ``pw`` can't be encoded as UTF-8."""
    salt = secrets.token_bytes(_SALT_BYTES)
    key = _scrypt(pw.encode("utf-8"), salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _KEY_BYTES)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(key)}"


def _parse_scrypt(fields: list[str]) -> tuple[int, int, int, bytes, bytes] | None:
    if len(fields) != 5 or not all(f.isascii() and f.isdigit() for f in fields[:3]):
        return None
    n, r, p = (int(f) for f in fields[:3])
    try:
        salt = base64.b64decode(fields[3], validate=True)
        key = base64.b64decode(fields[4], validate=True)
    except (binascii.Error, ValueError):
        return None
    if n < 2 or n & (n - 1) or not 1 <= r <= _MAX_R or not 1 <= p <= _MAX_P:
        return None
    if 128 * r * n > _MAXMEM // 2 or not salt or not _MIN_KEY_BYTES <= len(key) <= _MAX_KEY_BYTES:
        return None
    return n, r, p, salt, key


def verify_password(pw: str, stored: str) -> tuple[bool, bool]:
    """``(ok, needs_rehash)``. Never raises for a malformed ``stored`` value.

    ``scrypt$...`` is recomputed with its stored parameters; it needs a rehash when they differ
    from the current ones. ``md5$<hex>`` is an imported 2.x hash (MD5 of the UTF-8 password)
    and always needs a rehash when it matches. Digests are compared in constant time.
    """
    if not isinstance(stored, str) or not isinstance(pw, str):
        return False, False
    try:
        pw_bytes = pw.encode("utf-8")
    except UnicodeEncodeError:
        return False, False
    scheme, _, rest = stored.partition("$")
    if scheme == "md5":
        expected = rest.lower()
        if len(expected) != 32 or not expected.isascii():
            return False, False
        ok = hmac.compare_digest(hashlib.md5(pw_bytes).hexdigest().encode("ascii"), expected.encode("ascii"))
        return ok, ok
    if scheme == "scrypt":
        parsed = _parse_scrypt(rest.split("$"))
        if parsed is None:
            return False, False
        n, r, p, salt, key = parsed
        try:
            computed = _scrypt(pw_bytes, salt, n, r, p, len(key))
        except (ValueError, MemoryError):
            return False, False
        ok = hmac.compare_digest(computed, key)
        current = (n, r, p, len(salt), len(key)) == (_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _SALT_BYTES, _KEY_BYTES)
        return ok, ok and not current
    return False, False


_dummy_hash: str | None = None


def dummy_hash() -> str:
    """A scrypt hash of a random password, made once: checked when a login can't check a real
    scrypt hash, so every login does the same scrypt work."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(secrets.token_urlsafe(16))
    return _dummy_hash


def authenticate(store, name: str, password: str) -> User | None:
    """The user if ``name`` and ``password`` match, else None (web and API logins).

    Every call does one scrypt check: unknown names and non-scrypt (``md5$``) hashes are also
    checked against ``dummy_hash()``, so timing doesn't tell which names exist. A match whose
    hash is old (``md5$`` or old scrypt parameters) is rehashed and stored before returning.
    """
    user = store.get_user_by_name(name) if name else None
    stored = user.password_hash if user is not None else None
    if stored is None or not stored.startswith("scrypt$"):
        verify_password(password, dummy_hash())
    ok, needs_rehash = verify_password(password, stored) if stored else (False, False)
    if user is None or not ok:
        return None
    if needs_rehash:
        user = store.update_user(user.id, {"password_hash": hash_password(password)})
    return user


# ------------------------------------------------------------------------ tokens


def credential_stamp(user: User) -> str:
    """A digest of the user's role and password hash, kept with each API token and web session.

    A token or session is good only while its stamp still matches the user as the store has it,
    so a new password (every hash has a fresh salt) or a new role ends all of them at once,
    whoever wrote the change: the web pages, ``memoryserves-cli reset-admin`` or another process.
    A rename keeps them. The stamp is not a secret; it never leaves the server.
    """
    data = f"{user.role}\0{user.password_hash}".encode("utf-8", "surrogatepass")
    return hashlib.sha256(data).hexdigest()



class TokenStore:
    """API tokens, in memory, lost on restart; clients log in again on 401.

    A token is good for ``ttl`` after its last successful lookup (sliding expiry). ``lookup``
    re-reads the user from ``store`` every time, so a deletion takes effect at once, and a new
    password or role ends the token (``credential_stamp``). A token is bound to the user id; user
    ids are never reused (``users.id`` is AUTOINCREMENT), so a token can't pass to a later user,
    and a rename keeps the user's tokens.
    ``clock`` (seconds, monotonic) is injectable for tests. Thread-safe.
    """

    def __init__(self, store, ttl: timedelta = timedelta(hours=12), clock: Callable[[], float] = time.monotonic):
        self._store = store
        self._ttl = ttl.total_seconds()
        self._clock = clock
        self._lock = threading.Lock()
        self._tokens: dict[str, tuple[int, str, float]] = {}  # token -> (user id, credential stamp, expires at)

    def __len__(self) -> int:
        """The number of tokens held, expired ones not yet purged included (diagnostic)."""
        with self._lock:
            return len(self._tokens)

    def issue(self, user: User) -> str:
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        with self._lock:
            now = self._clock()
            for old in [t for t, (_, _, expires) in self._tokens.items() if expires <= now]:
                del self._tokens[old]
            self._tokens[token] = (user.id, credential_stamp(user), now + self._ttl)
        return token

    def lookup(self, token: str | None) -> User | None:
        """The token's user as the store has it now, else None (also when the user's password or
        role has changed since the token was issued). A hit restarts the ttl."""
        if not token:
            return None
        with self._lock:
            entry = self._tokens.get(token)
            if entry is None:
                return None
            user_id, stamp, expires = entry
            if self._clock() >= expires:
                del self._tokens[token]
                return None
        user = self._store.get_user(user_id)  # outside the lock: a store read can wait on a writer
        with self._lock:
            # Another lookup of this token may have slid its expiry meanwhile, so check that the
            # token is still held and unexpired, not that the entry is unchanged. A token's user
            # id and stamp never change, and a revoked token is never issued again.
            current = self._tokens.get(token)
            if current is None:
                return None  # revoked, or expired and purged, while the store was read
            now = self._clock()
            if now >= current[2] or user is None or credential_stamp(user) != stamp:
                del self._tokens[token]
                return None
            self._tokens[token] = (user_id, stamp, now + self._ttl)
        return user

    def revoke(self, token: str | None) -> None:
        with self._lock:
            self._tokens.pop(token, None)


# ------------------------------------------------------------------------ roles and privileges


def role_for(user: User | None) -> str:
    """``"anon"`` for no user or a role that isn't one of ``ROLES``."""
    if user is None or user.role not in ROLES:
        return "anon"
    return user.role


def has_priv(role: str, priv: str, privileges: Mapping[str, Mapping[str, bool]]) -> bool:
    """Whether ``role`` has ``priv`` in ``privileges`` (the stored setting, else the defaults).

    ``ValueError`` for a privilege not in ``PRIVILEGES``, which catches typos in handlers.
    """
    if priv not in PRIVILEGES:
        raise ValueError(f"unknown privilege {priv!r}")
    return bool(privileges.get(role, {}).get(priv, False))


def attribute_user(request_user: User | None, remote_ip: str, store) -> str:
    """The name for ``created_by``/``modified_by`` when the client sends none.

    The logged-in user, else the first user (by id) whose non-empty ``ip`` is ``remote_ip``
    (kept from 2.1.3's ``Api.getuser``), else ``"anonymous"``.
    """
    if request_user is not None:
        return request_user.name
    if remote_ip:
        for user in store.list_users():
            if user.ip == remote_ip:
                return user.name
    return "anonymous"
