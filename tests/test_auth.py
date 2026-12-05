"""memoryserves.auth (contract C4, design 5.2.3)."""

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest

from memoryserves import auth
from memoryserves.auth import (
    PRIVILEGES,
    ROLES,
    Forbidden,
    TokenStore,
    Unauthenticated,
    attribute_user,
    default_privileges,
    has_priv,
    hash_password,
    role_for,
    verify_password,
)
from memoryserves.model import User

HOUR = 3600.0
SCRYPT_RE = re.compile(r"^scrypt\$32768\$8\$1\$[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+$")
MD5_SECRET = "md5$5ebe2294ecd0e0f08eab7690d2a6ee69"  # hashlib.md5(b"secret")
# MD5 of the UTF-8 bytes of "パスワード", as 2.x hashed a Python 2 unicode password. Computed
# independently with .NET's MD5 over [Text.Encoding]::UTF8.GetBytes, and matches hashlib.
MD5_PASSWORD_JA = "md5$4bdfe7e594ac464a91fa62453879bd49"


class FakeClock:
    """A monotonic clock in seconds that tests move by hand."""

    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, hours):
        self.now += hours * HOUR


def scrypt_hash(pw, *, n=32768, r=8, p=1, salt=b"0123456789abcdef", dklen=32):
    """A stored hash in the C4 format, built independently of ``hash_password``."""
    key = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=256 * 1024 * 1024)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(key).decode()}"


# --------------------------------------------------------------------- 1. privileges


def test_privileges_and_roles_match_c4_in_order():
    assert PRIVILEGES == (
        "site_admin", "tm_create", "tm_read", "tm_update", "tm_delete",
        "rec_create", "rec_read", "rec_update", "rec_delete",
    )
    assert ROLES == ("admin", "user", "guest", "anon")


EXPECTED_DEFAULTS = {
    "admin": set(PRIVILEGES),
    "user": set(PRIVILEGES) - {"site_admin", "tm_delete"},
    "guest": {"tm_read", "rec_read"},
    "anon": {"tm_read", "rec_read", "rec_create", "rec_update"},
}


@pytest.mark.parametrize("role", ["admin", "user", "guest", "anon"])
@pytest.mark.parametrize(
    "priv",
    ["site_admin", "tm_create", "tm_read", "tm_update", "tm_delete", "rec_create", "rec_read", "rec_update", "rec_delete"],
)
def test_default_privileges_match_the_c4_table(role, priv):
    """36 asserted values (Q2, confirmed by the maintainer 2026-12-02). 2.x granted all of them."""
    assert default_privileges()[role][priv] is (priv in EXPECTED_DEFAULTS[role])


def test_default_privileges_have_exactly_the_c4_roles_and_privileges():
    privs = default_privileges()
    assert list(privs) == list(ROLES)
    for role in ROLES:
        assert list(privs[role]) == list(PRIVILEGES)


def test_default_privileges_is_a_fresh_copy_each_time():
    privs = default_privileges()
    privs["anon"]["site_admin"] = True
    assert default_privileges()["anon"]["site_admin"] is False


# --------------------------------------------------------------------- 2. hash_password


def test_hash_password_uses_the_c4_format():
    assert SCRYPT_RE.match(hash_password("secret"))


def test_hash_password_is_scrypt_with_the_c4_parameters_a_16_byte_salt_and_a_32_byte_key():
    _, n, r, p, salt_b64, key_b64 = hash_password("secret").split("$")
    salt = base64.b64decode(salt_b64, validate=True)
    key = base64.b64decode(key_b64, validate=True)
    assert (n, r, p) == ("32768", "8", "1")
    assert len(salt) == 16
    assert len(key) == 32
    expected = hashlib.scrypt(b"secret", salt=salt, n=32768, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)
    assert key == expected


def test_hash_password_salts_each_hash():
    assert hash_password("secret") != hash_password("secret")


def test_hash_password_hashes_the_utf8_bytes():
    stored = hash_password("パスワード")
    salt = base64.b64decode(stored.split("$")[4])
    expected = hashlib.scrypt("パスワード".encode(), salt=salt, n=32768, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)
    assert base64.b64decode(stored.split("$")[5]) == expected


# --------------------------------------------------------------------- 3. verify_password


def test_verify_right_scrypt_password():
    assert verify_password("secret", hash_password("secret")) == (True, False)


def test_verify_wrong_scrypt_password():
    assert verify_password("public", hash_password("secret")) == (False, False)


def test_verify_accepts_an_independently_built_c4_hash():
    assert verify_password("secret", scrypt_hash("secret")) == (True, False)


def test_verify_md5_secret_needs_rehash():
    assert verify_password("secret", MD5_SECRET) == (True, True)


def test_verify_md5_wrong_password():
    assert verify_password("public", MD5_SECRET) == (False, False)


def test_verify_md5_of_a_non_ascii_password_uses_its_utf8_bytes():
    assert verify_password("パスワード", MD5_PASSWORD_JA) == (True, True)


def test_verify_md5_accepts_upper_case_hex():
    assert verify_password("secret", MD5_SECRET.upper().replace("MD5$", "md5$")) == (True, True)


GOOD = scrypt_hash("secret")
# The salt and key of GOOD: each case below is malformed for one reason only. Cases that keep
# a prefix of the right key, or the right parameters in another spelling, would verify if
# they were accepted.
S, K = GOOD.split("$")[4:]


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "md5$",
        "bogus$x",
        GOOD[:-21],  # truncated: no longer valid base64
        GOOD[:-44] + base64.b64encode(base64.b64decode(K)[:3]).decode(),  # truncated to a 3-byte key
        f"scrypt$32768$8$1${S}${base64.b64encode(base64.b64decode(K)[:15]).decode()}",  # 15-byte key
        "md5",
        "secret",  # a bare password is never a hash
        "5ebe2294ecd0e0f08eab7690d2a6ee69",  # a 2.x bare hex hash: import writes md5$<hex>
        "md5$ünicode",
        "md5$5ebe2294ecd0e0f08eab7690d2a6ee6",  # 31 hex digits
        "md5$5ebe2294ecd0e0f08eab7690d2a6ee69$extra",
        "scrypt$",
        f"scrypt$32768$8$1${S}",
        f"scrypt$x$8$1${S}${K}",
        f"scrypt$32768$8$1$***${K}",
        f"scrypt$32768$8$1${S}$",
        f"scrypt$32768$8$1$${K}",
        f"scrypt$1000$8$1${S}${K}",  # n not a power of two
        f"scrypt$1$8$1${S}${K}",
        f"scrypt$1073741824$8$1${S}${K}",  # would need 1 TiB
        f"scrypt$32768$64$1${S}${K}",  # would need 256 MiB
        f"scrypt$32768$8$1000000${S}${K}",  # would run for hours
        f"scrypt$32768$0$1${S}${K}",
        f"scrypt$-32768$8$1${S}${K}",
        f"scrypt$３２768$8$1${S}${K}",  # full-width digits that int() would accept
        f"scrypt$32768$8$1${S}${K}$extra",
        "SCRYPT" + GOOD[6:],
    ],
)
def test_verify_malformed_stored_hashes_fail_without_raising(stored):
    assert verify_password("secret", stored) == (False, False)


@pytest.mark.parametrize("stored", [None, 42, b"md5$5ebe2294ecd0e0f08eab7690d2a6ee69"])
def test_verify_a_stored_value_that_is_not_text_fails_without_raising(stored):
    assert verify_password("secret", stored) == (False, False)


def test_verify_refuses_costly_stored_parameters_without_computing_them():
    """A corrupt row must not make a login run for a minute (p=1000 is 1000 times the work)."""
    started = time.perf_counter()
    assert verify_password("secret", f"scrypt$32768$8$1000${S}${K}") == (False, False)
    assert time.perf_counter() - started < 1.0


def test_verify_a_password_that_utf8_cannot_encode_fails_without_raising():
    """A JSON body can carry a lone surrogate; it is never a valid password."""
    assert verify_password("\ud800", MD5_SECRET) == (False, False)
    assert verify_password("\ud800", hash_password("secret")) == (False, False)


def test_hash_password_rejects_a_password_that_utf8_cannot_encode():
    with pytest.raises(ValueError):
        hash_password("\ud800")


@pytest.mark.parametrize(
    "params",
    [{"n": 16384}, {"r": 4}, {"p": 2}, {"salt": b"short salt"}, {"dklen": 16}],
    ids=["n", "r", "p", "salt-length", "key-length"],
)
def test_verify_scrypt_with_other_parameters_needs_rehash(params):
    assert verify_password("secret", scrypt_hash("secret", **params)) == (True, True)


def test_verify_wrong_password_with_other_parameters_does_not_ask_for_a_rehash():
    assert verify_password("public", scrypt_hash("secret", n=16384)) == (False, False)


def test_verify_compares_scrypt_keys_in_constant_time(monkeypatch):
    calls = []
    real_compare = hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real_compare(a, b)

    monkeypatch.setattr(auth.hmac, "compare_digest", spy)
    stored = scrypt_hash("secret")
    assert verify_password("public", stored) == (False, False)
    assert verify_password("secret", stored) == (True, False)
    assert len(calls) == 2
    assert all(isinstance(a, bytes) and len(a) == len(b) == 32 for a, b in calls)


def test_verify_compares_md5_digests_in_constant_time(monkeypatch):
    calls = []
    real_compare = hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real_compare(a, b)

    monkeypatch.setattr(auth.hmac, "compare_digest", spy)
    assert verify_password("public", MD5_SECRET) == (False, False)
    assert verify_password("secret", MD5_SECRET) == (True, True)
    assert len(calls) == 2


def test_rehash_on_login_replaces_the_md5_hash(store):
    """The callers' hand-off (steps 05 and 07): on (True, True) they store a new scrypt hash."""
    user = store.create_user("ryan", "user", MD5_SECRET)
    ok, needs_rehash = verify_password("secret", user.password_hash)
    assert (ok, needs_rehash) == (True, True)
    store.update_user(user.id, {"password_hash": hash_password("secret")})
    assert verify_password("secret", store.get_user(user.id).password_hash) == (True, False)


def test_2x_login_success_md5_user_gets_a_token(store):
    """2.x ``test_api.TestLogin.test_success`` (deferred from step 03).

    2.x: a user stored with ``make_hash("foo")`` logs in through the pickle API and gets a token
    that maps to that user. Here: the user's imported ``md5$`` hash verifies, a token is issued,
    and the token looks up to the same user. The login endpoint itself is step 07's.
    """
    user = store.create_user("spam", "user", "md5$" + hashlib.md5(b"foo").hexdigest(), ip="0.0.0.0")
    assert verify_password("foo", store.get_user_by_name("spam").password_hash)[0]
    tokens = TokenStore(store)
    assert tokens.lookup(tokens.issue(user)).name == "spam"


def test_2x_login_unknown_user_or_wrong_password_gets_no_match(store):
    """2.x ``test_admin.TestUsers.test_submitlogin_nouser`` / ``_passwords_dontmatch``: the
    credential checks. The form, redirect and message are step 05's."""
    assert store.get_user_by_name("ryan") is None
    store.create_user("ryan", "admin", hash_password("foo"), ip="1.1.1.1")
    assert verify_password("secret", store.get_user_by_name("ryan").password_hash) == (False, False)


# --------------------------------------------------------------------- 4. TokenStore


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def tokens(store, clock):
    return TokenStore(store, clock=clock)


@pytest.fixture
def ryan(store):
    return store.create_user("ryan", "user", hash_password("secret"))


def test_issue_then_lookup_returns_the_user(tokens, ryan):
    token = tokens.issue(ryan)
    assert tokens.lookup(token) == ryan


def test_tokens_are_at_least_43_url_safe_characters(tokens, ryan):
    token = tokens.issue(ryan)
    assert len(token) >= 43
    assert re.fullmatch(r"[A-Za-z0-9_-]+", token)


def test_tokens_come_from_secrets_token_urlsafe_32(monkeypatch, tokens, ryan):
    """256 bits from the OS CSPRNG (design 5.2.3)."""
    calls = []
    real_token = secrets.token_urlsafe

    def spy(nbytes):
        calls.append(nbytes)
        return real_token(nbytes)

    monkeypatch.setattr(auth.secrets, "token_urlsafe", spy)
    tokens.issue(ryan)
    assert calls == [32]


def test_tokens_are_distinct(tokens, ryan):
    assert len({tokens.issue(ryan) for _ in range(1000)}) == 1000


def test_an_unknown_token_looks_up_to_none(tokens, ryan):
    tokens.issue(ryan)
    assert tokens.lookup("not-a-token") is None
    assert tokens.lookup("") is None
    assert tokens.lookup(None) is None


def test_a_token_expires_after_12_hours(tokens, ryan, clock):
    token = tokens.issue(ryan)
    clock.advance(12.01)
    assert tokens.lookup(token) is None


def test_a_token_is_good_until_just_before_the_ttl_and_gone_at_it(tokens, ryan, clock):
    token = tokens.issue(ryan)
    clock.now += 12 * HOUR - 0.001
    assert tokens.lookup(token) == ryan
    clock.now += 12 * HOUR
    assert tokens.lookup(token) is None


def test_an_expired_token_stays_expired(tokens, ryan, clock):
    token = tokens.issue(ryan)
    clock.advance(13)
    assert tokens.lookup(token) is None
    clock.now -= 13 * HOUR  # even if time could run backwards, the token was dropped
    assert tokens.lookup(token) is None


def test_a_lookup_slides_the_expiry(tokens, ryan, clock):
    token = tokens.issue(ryan)
    clock.advance(11)
    assert tokens.lookup(token) == ryan
    clock.advance(11)  # 22 h after issue, 11 h after the last use
    assert tokens.lookup(token) == ryan
    clock.advance(12.01)
    assert tokens.lookup(token) is None


def test_a_failed_lookup_does_not_slide_the_expiry(tokens, store, ryan, clock):
    token = tokens.issue(ryan)
    clock.advance(11)
    assert tokens.lookup("other") is None
    clock.advance(1.01)
    assert tokens.lookup(token) is None


def test_the_ttl_is_configurable(store, ryan, clock):
    tokens = TokenStore(store, ttl=timedelta(minutes=5), clock=clock)
    token = tokens.issue(ryan)
    clock.now += 299
    assert tokens.lookup(token) == ryan
    clock.now += 300
    assert tokens.lookup(token) is None


def test_the_default_clock_is_monotonic(store, ryan):
    tokens = TokenStore(store)
    assert tokens.lookup(tokens.issue(ryan)) == ryan


def test_revoke_then_lookup_is_none_and_revoke_is_idempotent(tokens, ryan):
    token = tokens.issue(ryan)
    other = tokens.issue(ryan)
    tokens.revoke(token)
    assert tokens.lookup(token) is None
    tokens.revoke(token)
    tokens.revoke("never-issued")
    tokens.revoke(None)
    assert tokens.lookup(other) == ryan


def test_a_deleted_user_looks_up_to_none_at_once(tokens, store, ryan):
    token = tokens.issue(ryan)
    store.delete_user(ryan.id)
    assert tokens.lookup(token) is None


def test_a_token_never_passes_to_the_next_user_created(tokens, store, ryan):
    """``users.id`` is AUTOINCREMENT (maintainer decision 2026-12-02), so a deleted user's id is
    never given to a new user, and a token bound to the id can't pass to one."""
    token = tokens.issue(ryan)
    store.delete_user(ryan.id)
    mallory = store.create_user("mallory", "admin", hash_password("x"))
    assert mallory.id > ryan.id
    assert tokens.lookup(token) is None


class RevokingStore:
    """Delegates to a Store; revokes ``token`` while a lookup is reading the user."""

    def __init__(self, store):
        self._store = store
        self.tokens = None
        self.token = None

    def get_user(self, id):
        self.tokens.revoke(self.token)
        return self._store.get_user(id)


def test_a_token_revoked_during_a_lookup_stays_revoked(store, ryan):
    """``lookup`` reads the store outside its lock; a revoke in that window must win."""
    racing = RevokingStore(store)
    tokens = TokenStore(racing)
    racing.tokens, racing.token = tokens, tokens.issue(ryan)
    assert tokens.lookup(racing.token) is None
    assert len(tokens) == 0


class GatedStore:
    """Delegates to a Store; ``get_user`` waits until ``parties`` lookups are all reading."""

    def __init__(self, store, parties):
        self._store = store
        self._gate = threading.Barrier(parties, timeout=10)

    def get_user(self, id):
        self._gate.wait()
        return self._store.get_user(id)


def test_concurrent_lookups_of_one_token_all_find_the_user(store, ryan):
    """Review round 1: the slower of two lookups saw the faster one's slid entry and gave None."""
    tokens = TokenStore(GatedStore(store, 2))
    token = tokens.issue(ryan)
    results = []
    threads = [threading.Thread(target=lambda: results.append(tokens.lookup(token))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [r and r.name for r in results] == ["ryan", "ryan"]
    assert len(tokens) == 1


class ExpiringStore:
    """Delegates to a Store; moves the clock past the token's expiry while the user is read."""

    def __init__(self, store, clock):
        self._store, self._clock = store, clock

    def get_user(self, id):
        self._clock.advance(13)
        return self._store.get_user(id)


def test_a_token_that_expires_during_a_lookup_is_not_refreshed(store, ryan, clock):
    tokens = TokenStore(ExpiringStore(store, clock), clock=clock)
    token = tokens.issue(ryan)
    assert tokens.lookup(token) is None
    assert len(tokens) == 0


def test_issue_holds_the_lock_while_it_purges_and_adds(store, ryan):
    """The clock is read inside the lock: block it in one issue(), and a second must wait."""
    entered, release = threading.Event(), threading.Event()
    calls = []

    def clock():
        calls.append(None)
        if len(calls) == 1:
            entered.set()
            assert release.wait(10)
        return 0.0

    tokens = TokenStore(store, clock=clock)
    first = threading.Thread(target=tokens.issue, args=(ryan,))
    second = threading.Thread(target=tokens.issue, args=(ryan,))
    first.start()
    assert entered.wait(10)
    second.start()
    second.join(0.3)
    blocked = second.is_alive()
    release.set()
    first.join()
    second.join()
    assert blocked, "a second issue() ran while the first held the lock"
    assert len(tokens) == 2


def test_a_role_change_ends_the_token(tokens, store, ryan):
    """Review finding 5: a new role (or password) ends the user's tokens; they log in again."""
    token = tokens.issue(ryan)
    store.update_user(ryan.id, {"role": "guest"})
    assert tokens.lookup(token) is None
    store.update_user(ryan.id, {"role": "user"})
    assert tokens.lookup(token) is None  # revoked for good, even when the role is changed back
    assert tokens.lookup(tokens.issue(store.get_user(ryan.id))).role == "user"


def test_a_password_change_ends_the_token_but_a_rename_does_not(tokens, store, ryan):
    token = tokens.issue(ryan)
    store.update_user(ryan.id, {"name": "ryan2", "ip": "10.0.0.1"})
    assert tokens.lookup(token).name == "ryan2"
    store.update_user(ryan.id, {"password_hash": auth.hash_password("same-or-not")})
    assert tokens.lookup(token) is None


def test_lookup_returns_the_users_current_fields(tokens, store, ryan):
    token = tokens.issue(ryan)
    store.update_user(ryan.id, {"ip": "10.0.0.1"})
    assert tokens.lookup(token).ip == "10.0.0.1"


def test_a_renamed_user_keeps_their_tokens(tokens, store, ryan):
    """Tokens are bound to the user id only (maintainer decision 2026-12-02)."""
    token = tokens.issue(ryan)
    store.update_user(ryan.id, {"name": "ryan2"})
    assert tokens.lookup(token).name == "ryan2"
    assert tokens.lookup(token).name == "ryan2"


def test_expired_tokens_are_purged_when_tokens_are_issued(tokens, ryan, clock):
    for _ in range(100):
        tokens.issue(ryan)
    assert len(tokens) == 100
    clock.advance(13)
    tokens.issue(ryan)
    assert len(tokens) == 1


def test_tokens_are_per_token_store(store, ryan):
    first, second = TokenStore(store), TokenStore(store)
    assert second.lookup(first.issue(ryan)) is None


def test_concurrent_issue_and_lookup_from_8_threads(store):
    users = [store.create_user(f"u{i}", "user", "md5$") for i in range(8)]
    tokens = TokenStore(store)
    barrier = threading.Barrier(8)
    errors, issued = [], [[] for _ in range(8)]

    def work(i):
        try:
            barrier.wait()
            for _ in range(500):
                token = tokens.issue(users[i])
                issued[i].append(token)
                found = tokens.lookup(token)
                assert found is not None and found.id == users[i].id
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(tokens) == 4000
    for i, mine in enumerate(issued):
        assert len(mine) == 500
        assert all(tokens.lookup(token).id == users[i].id for token in mine)


def test_concurrent_revoke_and_lookup_from_8_threads(store, ryan):
    tokens = TokenStore(store)
    all_tokens = [tokens.issue(ryan) for _ in range(2000)]
    barrier = threading.Barrier(8)
    errors = []

    def work(i):
        try:
            barrier.wait()
            for token in all_tokens[i::8]:
                tokens.lookup(token)
                tokens.revoke(token)
                assert tokens.lookup(token) is None
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(tokens) == 0


# --------------------------------------------------------------------- 5. roles and privileges


def _user(role):
    return User(id=1, name="x", role=role, password_hash="", ip="")


def test_role_for_none_is_anon():
    assert role_for(None) == "anon"


@pytest.mark.parametrize("role", ROLES)
def test_role_for_returns_the_users_role(role):
    assert role_for(_user(role)) == role


@pytest.mark.parametrize("role", ["", "spam", "Admin", None])
def test_role_for_an_unknown_role_is_anon(role):
    assert role_for(_user(role)) == "anon"


def test_anon_can_update_records_but_not_delete_them():
    privs = default_privileges()
    assert has_priv("anon", "rec_update", privs)
    assert not has_priv("anon", "rec_delete", privs)


def test_user_cannot_delete_memories():
    assert not has_priv("user", "tm_delete", default_privileges())


def test_guest_cannot_create_records():
    assert not has_priv("guest", "rec_create", default_privileges())


@pytest.mark.parametrize("priv", PRIVILEGES)
def test_admin_can_do_everything(priv):
    assert has_priv("admin", priv, default_privileges())


def test_has_priv_rejects_an_unknown_privilege():
    with pytest.raises(ValueError, match="rec_destroy"):
        has_priv("admin", "rec_destroy", default_privileges())


def test_has_priv_reads_the_given_privileges_not_the_defaults():
    """A migrated install keeps its 2.x privileges (step 06 copies them)."""
    migrated = {role: {priv: True for priv in PRIVILEGES} for role in ROLES}
    assert has_priv("anon", "site_admin", migrated)
    assert not has_priv("admin", "tm_create", {"admin": {"tm_create": False}})


def test_has_priv_is_false_for_a_missing_role_or_privilege():
    assert not has_priv("anon", "tm_read", {})
    assert not has_priv("anon", "tm_read", {"anon": {}})
    assert not has_priv("nobody", "tm_read", default_privileges())


# --------------------------------------------------------------------- 6. attribute_user


def test_a_request_user_wins_over_an_ip_match(store):
    store.create_user("by-ip", "user", "md5$", ip="10.0.0.5")
    me = store.create_user("me", "user", "md5$", ip="10.0.0.9")
    assert attribute_user(me, "10.0.0.5", store) == "me"


def test_an_ip_match_names_that_user(store):
    store.create_user("other", "user", "md5$", ip="10.0.0.1")
    store.create_user("by-ip", "user", "md5$", ip="10.0.0.5")
    assert attribute_user(None, "10.0.0.5", store) == "by-ip"


def test_the_first_ip_match_by_id_wins(store):
    store.create_user("first", "user", "md5$", ip="10.0.0.5")
    store.create_user("second", "user", "md5$", ip="10.0.0.5")
    assert attribute_user(None, "10.0.0.5", store) == "first"


def test_an_empty_ip_never_matches_an_empty_remote_ip(store):
    store.create_user("no-ip", "user", "md5$")
    assert attribute_user(None, "", store) == "anonymous"


def test_no_match_is_anonymous(store):
    store.create_user("other", "user", "md5$", ip="10.0.0.1")
    assert attribute_user(None, "10.0.0.2", store) == "anonymous"
    assert attribute_user(None, "10.0.0.1 ", store) == "anonymous"


# --------------------------------------------------------------------- 7. errors


def test_forbidden_names_the_privilege():
    err = Forbidden("rec_delete")
    assert err.priv == "rec_delete"
    assert "rec_delete" in str(err)
    assert isinstance(err, Exception)


def test_unauthenticated_is_a_plain_exception():
    with pytest.raises(Unauthenticated):
        raise Unauthenticated("token expired")


def test_auth_does_not_import_cherrypy():
    """Mapping errors to HTTP responses is steps 05 and 07's; auth stays framework-free."""
    source = Path(auth.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+cherrypy", source, re.MULTILINE)


# ---------------------------------------------------------------------------- authenticate (step 07)


def test_authenticate_returns_the_user_and_rehashes_md5(store):
    user = store.create_user("old", "user", "md5$37b51d194a7513e45b56f6524f2d51f2")  # "bar"
    assert auth.authenticate(store, "old", "bar").id == user.id
    assert verify_password("bar", store.get_user(user.id).password_hash) == (True, False)


def test_authenticate_fails_alike_for_unknown_names_and_wrong_passwords(store, monkeypatch):
    store.create_user("ann", "user", auth.hash_password("right"))
    store.create_user("old", "user", "md5$37b51d194a7513e45b56f6524f2d51f2")
    schemes = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda pw, stored: schemes.append(stored[:6]) or real(pw, stored))
    for name, password in (("nobody", "x"), ("ann", "wrong"), ("old", "wrong"), ("", "x")):
        schemes.clear()
        assert auth.authenticate(store, name, password) is None
        assert "scrypt" in schemes, name
