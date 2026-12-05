import io
import re
import urllib.parse
from dataclasses import dataclass, field
from http.cookies import SimpleCookie

import pytest

from memoryserves import app
from memoryserves.store import Store

AWAITING_PORT = "2.x test awaiting port"


def pytest_collection_modifyitems(config, items):
    skip = pytest.mark.skip(reason=AWAITING_PORT)
    for item in items:
        if item.get_closest_marker("legacy_port"):
            item.add_marker(skip)


_REAL_2X_FOLDERS = app.legacy_2x_folders


@pytest.fixture(autouse=True)
def no_real_2x_folders(monkeypatch):
    """Never search this computer's %ProgramData% or %LOCALAPPDATA% for 2.x data
    (``app.legacy_2x_folders`` still maps an ``env`` it is given)."""
    monkeypatch.setattr(app, "legacy_2x_folders", lambda env=None: [] if env is None else _REAL_2X_FOLDERS(env))


@pytest.fixture
def store(tmp_path):
    """An empty Store in ``tmp_path`` (contract C1)."""
    opened = Store.open(tmp_path / "memoryserves.db")
    yield opened
    opened.close()


# ---------------------------------------------------------------------------- app_client (C1)

CSRF_FIELD = re.compile(r'name="csrf_token" value="([^"]+)"')


@dataclass
class Response:
    status: int
    headers: list[tuple[str, str]]
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def header(self, name: str) -> str | None:
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return None

    def header_values(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key.lower() == name.lower()]

    @property
    def location(self) -> str:
        """The redirect target as a path (with query), or ""."""
        target = self.header("Location") or ""
        parts = urllib.parse.urlsplit(target)
        return parts.path + ("?" + parts.query if parts.query else "")

    def csrf_token(self) -> str | None:
        found = CSRF_FIELD.search(self.text)
        return found.group(1) if found else None


@dataclass
class Upload:
    """A file for a multipart POST field."""

    filename: str
    content: bytes
    content_type: str = "application/octet-stream"


@dataclass
class AppClient:
    """The web application called in-process through WSGI: no socket, no thread.

    Keeps the session cookie between requests like a browser. ``remote_addr`` is the client IP
    the server sees (loopback unless a test says otherwise).
    """

    state: object
    tree: object
    cookies: dict[str, str] = field(default_factory=dict)
    remote_addr: str = "127.0.0.1"

    def request(self, method: str, path: str, data=None, *, headers=None, remote_addr=None,
                json_body: bytes | None = None, content_type: str | None = None,
                protocol: str = "HTTP/1.1") -> Response:
        """``data`` is form fields (or a query string for GET); ``json_body`` is raw bytes sent
        as ``application/json`` (the API), or as ``content_type`` when given. A header given as
        None is not sent (``{"Host": None}`` sends no ``Host``)."""
        path, _, query = path.partition("?")
        body = b""
        if json_body is not None:
            body = json_body
            if content_type is None:  # "" sends no Content-Type at all
                content_type = "application/json; charset=utf-8" if body else None
        elif data is not None:
            if isinstance(data, dict) and any(isinstance(v, Upload) for v in data.values()):
                body, content_type = _multipart(data)
            else:
                pairs = data.items() if isinstance(data, dict) else data
                flat = [(k, v) for k, vs in pairs for v in (vs if isinstance(vs, list | tuple) else [vs])]
                encoded = urllib.parse.urlencode(flat)
                if method == "GET":
                    query = "&".join(q for q in (query, encoded) if q)
                else:
                    body = encoded.encode("ascii")
                    content_type = "application/x-www-form-urlencoded"
        environ = {
            "REQUEST_METHOD": method,
            "SCRIPT_NAME": "",
            "PATH_INFO": urllib.parse.unquote(path),
            "QUERY_STRING": query,
            "SERVER_NAME": "127.0.0.1",
            "SERVER_PORT": str(self.state.port),
            "SERVER_PROTOCOL": protocol,
            "REMOTE_ADDR": remote_addr or self.remote_addr,
            "REMOTE_PORT": "50000",
            "HTTP_HOST": f"127.0.0.1:{self.state.port}",
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(body),
            "wsgi.errors": io.StringIO(),
            "wsgi.multithread": False,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
            "CONTENT_LENGTH": str(len(body)),
        }
        if content_type:
            environ["CONTENT_TYPE"] = content_type
        if self.cookies:
            environ["HTTP_COOKIE"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        for key, value in (headers or {}).items():
            if value is None:
                environ.pop("HTTP_" + key.upper().replace("-", "_"), None)
            else:
                environ["HTTP_" + key.upper().replace("-", "_")] = value

        captured = {}

        def start_response(status, response_headers, exc_info=None):
            captured["status"] = int(status.split()[0])
            captured["headers"] = list(response_headers)

        chunks = self.tree(environ, start_response)
        try:
            content = b"".join(chunks)
        finally:
            if hasattr(chunks, "close"):
                chunks.close()
        response = Response(captured["status"], captured["headers"], content)
        for raw in response.header_values("Set-Cookie"):
            for name, morsel in SimpleCookie(raw).items():
                self.cookies[name] = morsel.value
        return response

    def get(self, path: str, params=None, **kwargs) -> Response:
        return self.request("GET", path, params, **kwargs)

    def post(self, path: str, data=None, **kwargs) -> Response:
        return self.request("POST", path, data if data is not None else {}, **kwargs)

    def token(self) -> str:
        """This session's CSRF token, as a page's forms carry it."""
        token = self.get("/users/login/").csrf_token()
        assert token, "no CSRF token on the login page"
        return token

    def submit(self, path: str, data=None, **kwargs) -> Response:
        """POST like a form on one of our pages: with this session's CSRF token."""
        fields = dict(data or {})
        fields["csrf_token"] = self.token()
        return self.post(path, fields, **kwargs)

    def login(self, username: str, password: str) -> Response:
        response = self.submit("/users/submitlogin", {"name": username, "password": password, "next": "/"})
        assert response.status == 303, response.status
        return response

    def logout(self) -> Response:
        return self.submit("/users/logout", {"next": "/"})


def _multipart(data: dict) -> tuple[bytes, str]:
    boundary = "----memoryservestestboundary"
    out = io.BytesIO()
    for name, value in data.items():
        out.write(f"--{boundary}\r\n".encode())
        if isinstance(value, Upload):
            out.write(f'Content-Disposition: form-data; name="{name}"; filename="{value.filename}"\r\n'.encode())
            out.write(f"Content-Type: {value.content_type}\r\n\r\n".encode())
            out.write(value.content)
        else:
            out.write(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
            out.write(str(value).encode("utf-8"))
        out.write(b"\r\n")
    out.write(f"--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


@pytest.fixture
def app_state(store, tmp_path):
    """The ``AppState`` the ``app_client`` serves: the ``store`` fixture, a ``tmp_path`` data
    folder, and a quit hook that records calls instead of stopping anything."""
    from memoryserves.app import AppState

    state = AppState(store=store, data_folder=tmp_path, host="127.0.0.1", port=8765)
    state.quit_requests = []
    state.request_quit = lambda: state.quit_requests.append(True)
    return state


@pytest.fixture
def app_client(app_state):
    """The web application mounted in-process against the ``store`` fixture (contract C1).

    ``app_client.login(username, password)`` logs in through the web form.
    """
    from memoryserves.app import build_tree

    return AppClient(app_state, build_tree(app_state))
