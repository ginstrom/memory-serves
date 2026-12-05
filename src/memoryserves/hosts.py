"""Which ``Host`` names the server answers to (DNS rebinding; review finding 1).

A web page on another site can point its own name at this server's address and then use the
visitor's browser to read and write through the web UI or the API (``anon`` may read and add
records). The browser sends that site's name in ``Host``, so the web UI and the API answer only to:

- an IP address (v4 or v6, any port);
- ``localhost`` (and names under ``.localhost``, which browsers resolve to this computer);
- this computer's name, short or full (``socket.gethostname``, ``socket.getfqdn``), and its mDNS name
  ``<short name>.local``;
- the configured host (``AppState.host``: ``--display-host``, or the address shown in connection strings);
- the names in the ``allowed_hosts`` setting (Preferences), for DNS aliases.

Names compare without regard to case or a trailing dot. A malformed header (text after ``]`` that isn't
``:port``, a port that isn't digits, a name with characters DNS names don't have) is refused. A request without a ``Host`` header (HTTP/1.0)
is served: browsers always send one, so it can't come from a rebinding page. An empty name is refused.
"""

import functools
import ipaddress
import re
import socket

SETTING = "allowed_hosts"
LOOPBACK_NAMES = ("localhost", "localhost.")
MAX_NAME = 253
_NAME = re.compile(r"[a-z0-9_]([a-z0-9_-]{0,62})(\.[a-z0-9_]([a-z0-9_-]{0,62}))*\.?")


_PORT = re.compile(r"(:[0-9]{1,5})?")


def host_name(header: str) -> str:
    """The host part of a ``Host`` header, lowercased, without port or IPv6 brackets; "" if the
    header is malformed: after ``]``, or after a name, only ``:port`` may follow, and the name must be
    an IP address or a DNS name (``_NAME``)."""
    header = header.strip().lower()
    if header.startswith("["):
        inside, bracket, rest = header[1:].partition("]")
        if not bracket or not _PORT.fullmatch(rest) or not is_ip(inside):
            return ""
        return inside
    if header.count(":") == 1:
        header, _, port = header.partition(":")
        if not _PORT.fullmatch(":" + port):
            return ""
    if not (is_ip(header) or _NAME.fullmatch(header)):
        return ""
    return header


def normalize(name: str) -> str:
    return name.strip().lower().rstrip(".")


@functools.cache
def computer_names() -> frozenset[str]:
    """This computer's names, short and full, lowercased (looked up once: ``getfqdn`` may ask DNS)."""
    names = set()
    for lookup in (socket.gethostname, socket.getfqdn):
        try:
            name = normalize(lookup())
        except OSError:
            continue
        if name:
            names.update((name, name.partition(".")[0]))
    return frozenset(names)


def is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def valid_name(name: str) -> bool:
    """Whether ``name`` (normalized) can go in the ``allowed_hosts`` setting: a DNS name or an IP address."""
    return bool(name) and len(name) <= MAX_NAME and (_NAME.fullmatch(name) is not None or is_ip(name))


def parse_setting(text: str) -> tuple[list[str], list[str]]:
    """Names from the Preferences field (separated by commas, spaces or lines): ``(names, bad ones)``."""
    names, bad = [], []
    for item in re.split(r"[\s,]+", text or ""):
        name = normalize(item)
        if not name:
            continue
        if not valid_name(name):
            bad.append(item.strip())
        elif name not in names:
            names.append(name)
    return names, bad


def allowed_names(store) -> frozenset[str]:
    """The ``allowed_hosts`` setting, normalized; empty without a store or setting."""
    value = store.get_setting(SETTING) if store is not None else None
    if not isinstance(value, list):
        return frozenset()
    return frozenset(normalize(v) for v in value if isinstance(v, str) and normalize(v))


def is_allowed(header: str | None, state) -> bool:
    """Whether a request with this ``Host`` header (None: none sent) may be served."""
    if header is None:
        return True
    name = normalize(host_name(header))
    if not name:
        return False
    if is_ip(name) or name == "localhost" or name.endswith(".localhost"):
        return True
    computer = computer_names()
    if name in computer or name == normalize(state.host or ""):
        return True
    short, _, domain = name.partition(".")
    if domain == "local" and short in computer:  # the computer's mDNS name on the LAN
        return True
    return name in allowed_names(state.store)
