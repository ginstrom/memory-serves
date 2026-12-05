"""JSON API v1 (contract C5; the spec is ``docs/api/v1.md``).

Mounted at ``/api`` (and ``GoneRoot`` at ``/jsonapi``). Every request under ``/api/`` goes
through ``ApiRoot.default``: ``/api/v1/...`` goes to ``dispatch``, the single entry point of
every v1 route (routing table ``ROUTES``, auth, the import-failed check, error mapping); every
other ``/api/`` path gets 410. Nothing under ``/api/`` returns HTML, sets a cookie or reads a
session: API auth is the ``Authorization: Bearer`` token alone.

Import-failed mode (C8): while ``state.store`` is None, every v1 path but ``GET``/``HEAD /info``
returns 500 with ``IMPORT_FAILED``, unknown paths and wrong methods included: ``dispatch`` asks
step 06's ``app.import_failed_api_error`` before routing.
"""

import json
import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass

import cherrypy

from memoryserves import __version__, auth, export, lookup, settings
from memoryserves.model import Memory, Record, format_time, parse_time
from memoryserves.store import KeyConflict, NotFound

logger = logging.getLogger(__name__)

API_VERSION = 1
GONE_MESSAGE = "Memory Serves 3 uses /api/v1/. Update Felix to 3.1 or later."
IMPORT_FAILED = "Memory Serves could not import Memory Serves 2.x data. See the server log."
LOGIN_FAILED = "User name or password incorrect."
UNAUTHENTICATED = "The token is missing, unknown or expired. Log in again."
INTERNAL = "Internal server error. See the server log."
MAX_BODY_BYTES = 16 * 1024 * 1024
MAX_PAGE_SIZE = 500
MAX_INT = 2**63 - 1  # SQLite INTEGER
DEFAULT_PAGE_SIZE = 100
JSON_TYPE = "application/json; charset=utf-8"

_MEMORY_INPUT_TEXT = ("name", "creator", "client", "notes", "source_language", "target_language", "modified_by")
_MEMORY_INPUT_TIMES = ("created_on", "modified_on")
_RECORD_INPUT_TEXT = ("source", "trans", "context", "created_by", "modified_by")
_RECORD_INPUT_TIMES = ("date_created", "last_modified")


@dataclass
class Download:
    """A handler's file answer: sent as an attachment, not as JSON."""

    data: bytes
    filename: str
    content_type: str


class ApiError(Exception):
    """An error response: HTTP ``status``, C5 ``code`` and ``message``."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def bad_request(message: str) -> ApiError:
    return ApiError(400, "bad_request", message)


def not_found(message: str) -> ApiError:
    return ApiError(404, "not_found", message)


def _no_memory(memory_id: int) -> ApiError:
    return not_found(f"There is no memory with ID {memory_id}.")


def _no_record(memory_id: int, record_id: int) -> ApiError:
    return not_found(f"There is no record with ID {record_id} in memory {memory_id}.")


# ---------------------------------------------------------------------------- JSON out


def _dumps(value) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:  # lone surrogates (Felix's UTF-16 can send them): escape instead
        return json.dumps(value).encode("ascii")


def error_body(code: str, message: str) -> bytes:
    return _dumps({"error": {"code": code, "message": message}})


def memory_json(memory: Memory, size: int) -> dict:
    """A C5 Memory object, fields in C5 order."""
    return {
        "id": memory.id, "name": memory.name, "memtype": memory.memtype, "size": size,
        "creator": memory.creator, "created_on": format_time(memory.created_on), "client": memory.client,
        "notes": memory.notes, "source_language": memory.source_language,
        "target_language": memory.target_language, "modified_by": memory.modified_by,
        "modified_on": format_time(memory.modified_on),
    }  # fmt: skip


def record_json(record: Record) -> dict:
    """A C5 Record object, fields in C5 order."""
    return {
        "id": record.id, "memory_id": record.memory_id, "source": record.source, "trans": record.trans,
        "context": record.context, "created_by": record.created_by, "modified_by": record.modified_by,
        "date_created": format_time(record.date_created), "last_modified": format_time(record.last_modified),
        "reliability": record.reliability, "validated": bool(record.validated), "ref_count": record.ref_count,
    }  # fmt: skip


# ---------------------------------------------------------------------------- JSON in


def _is_json(content_type: str) -> bool:
    media_type = content_type.split(";", 1)[0].strip().lower()
    return media_type == "application/json"


def _read_body() -> dict:
    """The request body as a JSON object (400 otherwise). An empty body is ``{}``.

    A body must be declared ``application/json`` (charset parameters allowed): a cross-site page
    can send ``text/plain`` or a form without a CORS preflight, and ``anon`` may write records.
    A body must have a ``Content-Length``; chunked bodies are refused rather than misread.
    """
    request = cherrypy.serving.request
    if request.headers.get("Transfer-Encoding"):
        raise bad_request("Send the request body with a Content-Length (chunked bodies are not accepted).")
    header = request.headers.get("Content-Length")
    try:
        length = int(header) if header else 0
    except ValueError:
        raise bad_request("Content-Length is not a number.") from None
    if length < 0 or length > MAX_BODY_BYTES:
        raise bad_request(f"The request body must be at most {MAX_BODY_BYTES} bytes.")
    raw = request.rfile.read(length) if length else b""
    if not raw.strip():
        return {}
    if not _is_json(request.headers.get("Content-Type", "")):
        raise bad_request("The request body must be JSON, sent as Content-Type: application/json.")
    try:
        text = raw.decode("utf-8")  # strict: invalid UTF-8 is an error
    except UnicodeDecodeError:
        raise bad_request("The request body is not valid UTF-8.") from None
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):  # RecursionError: nested too deeply
        raise bad_request("The request body is not valid JSON.") from None
    if not isinstance(value, dict):
        raise bad_request("The request body must be a JSON object.")
    return value


def _text(body: dict, name: str, *, required: bool = False) -> str | None:
    value = body.get(name)
    if value is None:
        if required:
            raise bad_request(f"'{name}' is required.")
        return None
    if not isinstance(value, str):
        raise bad_request(f"'{name}' must be a string.")
    return value


def _range_message(name: str, lo: int, hi: int | None) -> str:
    return f"'{name}' must be {lo}-{hi}." if hi is not None else f"'{name}' must be at least {lo}."


def _int(body: dict, name: str, lo: int, hi: int | None) -> int | None:
    value = body.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise bad_request(f"'{name}' must be an integer.")
    if value < lo or (hi is not None and value > hi):
        raise bad_request(_range_message(name, lo, hi))
    return value


def _min_score(body: dict) -> float:
    value = body.get("min_score")
    if value is None:
        raise bad_request("'min_score' is required.")
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise bad_request("'min_score' must be a number.")
    if not 0 <= value <= 1:
        raise bad_request("'min_score' must be between 0 and 1.")
    return float(value)


def _field(body: dict) -> str:
    value = body.get("field", "source")
    if value not in lookup.FIELDS:
        raise bad_request("'field' must be \"source\" or \"trans\".")
    return value


def _strings(body: dict, text_names, time_names) -> dict:
    """Text fields as given; time fields parsed here (400 if they aren't ISO 8601 with a zone),
    so every field the store gets is already valid."""
    values = {}
    for name in text_names:
        text = _text(body, name)
        if text is not None:
            values[name] = text
    for name in time_names:
        text = _text(body, name)
        if text:
            try:
                values[name] = parse_time(text)
            except ValueError:
                raise bad_request(f"'{name}' must be an ISO 8601 time with a zone, such as 2026-11-30T08:00:00Z.") from None
    return values


def memory_input(body: dict) -> dict:
    """The memory fields a request sets, type-checked. Unknown fields (``id``) are ignored."""
    values = _strings(body, _MEMORY_INPUT_TEXT, _MEMORY_INPUT_TIMES)
    if body.get("memtype") is not None:
        if body["memtype"] not in ("m", "g"):
            raise bad_request("'memtype' must be \"m\" or \"g\".")
        values["memtype"] = body["memtype"]
    return values


def record_input(body: dict) -> dict:
    """The record fields a request sets, type-checked. Unknown fields (``id``) are ignored."""
    values = _strings(body, _RECORD_INPUT_TEXT, _RECORD_INPUT_TIMES)
    for name, hi in (("reliability", 9), ("ref_count", MAX_INT)):
        number = _int(body, name, 0, hi)
        if number is not None:
            values[name] = number
    if body.get("validated") is not None:
        if not isinstance(body["validated"], bool):
            raise bad_request("'validated' must be true or false.")
        values["validated"] = body["validated"]
    return values


def _query_int(params: dict, name: str, default: int, lo: int, hi: int | None) -> int:
    raw = params.get(name)
    if raw is None or raw == "":
        return default
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,9}", raw):
        raise bad_request(f"'{name}' must be a whole number.")
    value = int(raw)
    if value < lo or (hi is not None and value > hi):
        raise bad_request(_range_message(name, lo, hi))
    return value


# ---------------------------------------------------------------------------- requests


@dataclass
class Call:
    """One API request as the handlers see it."""

    state: object
    user: object  # model.User | None (anon)
    token: str | None
    params: dict
    _body: dict | None = None

    @property
    def store(self):
        return self.state.store

    @property
    def body(self) -> dict:
        if self._body is None:
            self._body = _read_body()
        return self._body

    def has(self, priv: str) -> bool:
        privileges = self.store.get_setting("privileges") or auth.default_privileges()
        return auth.has_priv(auth.role_for(self.user), priv, privileges)

    def require(self, priv: str) -> None:
        if not self.has(priv):
            raise auth.Forbidden(priv)

    def attribution(self) -> str:
        return auth.attribute_user(self.user, cherrypy.serving.request.remote.ip or "", self.store)

    def memory(self, memory_id: int) -> Memory:
        memory = self.store.get_memory(memory_id)
        if memory is None:
            raise _no_memory(memory_id)
        return memory

    def memory_out(self, memory: Memory) -> dict:
        return memory_json(memory, self.store.memory_size(memory.id))


# ---------------------------------------------------------------------------- handlers
# Each returns (status, body); a body of None is no content.


def info(call: Call):
    store = call.store
    flags = settings.normalize_flags(settings.DEFAULTS)
    one_trans = settings.DEFAULTS["one_trans_per_source"]
    if store is not None:
        flags = settings.normalize_flags({key: store.get_setting(key) for key in settings.NORMALIZE_KEYS})
        one_trans = bool(store.get_setting("one_trans_per_source"))
    return 200, {
        "product": "Memory Serves", "version": __version__, "api_version": API_VERSION,
        "normalize": flags, "one_trans_per_source": one_trans, "max_results": settings.MAX_NUM_RESULTS,
    }  # fmt: skip


def login(call: Call):
    username = _text(call.body, "username", required=True)
    password = _text(call.body, "password", required=True)
    user = auth.authenticate(call.store, username, password)
    if user is None:
        raise ApiError(401, "unauthenticated", LOGIN_FAILED)
    token = call.state.tokens.issue(user)
    logger.info("API login: %s", user.name)
    return 200, {"token": token, "user": {"name": user.name, "role": auth.role_for(user)}}


def logout(call: Call):
    if call.user is None:
        raise auth.Unauthenticated
    call.state.tokens.revoke(call.token)
    return 204, None


def list_memories(call: Call):
    call.require("tm_read")
    return 200, {"memories": [call.memory_out(m) for m in call.store.list_memories()]}


def create_memory(call: Call):
    call.require("tm_create")
    values = memory_input(call.body)
    if not values.get("name"):
        raise bad_request("'name' is required.")
    if "memtype" not in values:
        raise bad_request("'memtype' is required.")
    who = call.attribution()
    values.setdefault("creator", who)
    values.setdefault("modified_by", who)
    return 201, call.memory_out(call.store.create_memory(values))


def get_memory(call: Call, memory_id: int):
    call.require("tm_read")
    return 200, call.memory_out(call.memory(memory_id))


def patch_memory(call: Call, memory_id: int):
    call.require("tm_update")
    values = memory_input(call.body)
    if "name" in values and not values["name"]:
        raise bad_request("'name' can't be empty.")
    values.setdefault("modified_by", call.attribution())
    try:
        memory = call.store.update_memory(memory_id, values)
    except NotFound:
        raise _no_memory(memory_id) from None
    return 200, call.memory_out(memory)


def delete_memory(call: Call, memory_id: int):
    call.require("tm_delete")
    if not call.store.delete_memory(memory_id):
        raise _no_memory(memory_id)
    return 204, None


def list_records(call: Call, memory_id: int):
    call.require("rec_read")
    page = _query_int(call.params, "page", 1, 1, None)
    page_size = _query_int(call.params, "page_size", DEFAULT_PAGE_SIZE, 1, MAX_PAGE_SIZE)
    call.memory(memory_id)
    records = call.store.list_records(memory_id, (page - 1) * page_size, page_size)
    return 200, {
        "page": page, "page_size": page_size, "total": call.store.memory_size(memory_id),
        "records": [record_json(r) for r in records],
    }  # fmt: skip


def get_record(call: Call, memory_id: int, record_id: int):
    call.require("rec_read")
    record = call.store.get_record(memory_id, record_id)
    if record is None:
        call.memory(memory_id)  # say which is missing
        raise _no_record(memory_id, record_id)
    return 200, record_json(record)


def add_record(call: Call, memory_id: int):
    call.require("rec_create")
    values = record_input(call.body)
    if not values.get("source") or not values.get("trans"):
        raise bad_request("A record needs a non-empty 'source' and 'trans'.")
    who = call.attribution()
    values.setdefault("modified_by", who)
    try:
        record, created = call.store.upsert_record(
            memory_id, values, allow_update=call.has("rec_update"), new_defaults={"created_by": who}
        )
    except KeyConflict:  # the key exists and the caller may not update it
        raise auth.Forbidden("rec_update") from None
    except NotFound:
        raise _no_memory(memory_id) from None
    return (201 if created else 200), record_json(record)


def update_record(call: Call, memory_id: int, record_id: int):
    call.require("rec_update")
    values = record_input(call.body)
    for name in ("source", "trans"):
        if name in values and not values[name]:
            raise bad_request(f"'{name}' can't be empty.")
    values.setdefault("modified_by", call.attribution())
    try:
        record = call.store.update_record(memory_id, record_id, values)
    except NotFound:
        raise _no_record(memory_id, record_id) from None
    except KeyConflict:
        raise ApiError(409, "conflict", "Another record in this memory has that key (source and translation).") from None
    return 200, record_json(record)


def delete_record(call: Call, memory_id: int, record_id: int):
    call.require("rec_delete")
    if not call.store.delete_record(memory_id, record_id):
        raise _no_record(memory_id, record_id)
    return 204, None


def _records(call: Call, memory_id: int, ids) -> dict[int, Record]:
    """The records for ``ids``; one deleted since the cache snapshot is left out."""
    found = {}
    for record_id in ids:
        record = call.store.get_record(memory_id, record_id)
        if record is not None:
            found[record_id] = record
    return found


def _matches(call: Call, memory_id: int, hits) -> dict:
    records = _records(call, memory_id, [rid for rid, _ in hits])
    return {"matches": [
        {**record_json(records[rid]), "score": round(score, 6)} for rid, score in hits if rid in records
    ]}  # fmt: skip


def _run_lookup(memory_id: int, run: Callable):
    try:
        return run()
    except NotFound:
        raise _no_memory(memory_id) from None


def search(call: Call, memory_id: int):
    call.require("rec_read")
    query, min_score, field = _text(call.body, "query", required=True), _min_score(call.body), _field(call.body)
    hits = _run_lookup(memory_id, lambda: lookup.search(call.store, memory_id, query, field, min_score))
    return 200, _matches(call, memory_id, hits)


def gloss(call: Call, memory_id: int):
    call.require("rec_read")
    query, min_score = _text(call.body, "query", required=True), _min_score(call.body)
    hits = _run_lookup(memory_id, lambda: lookup.gloss(call.store, memory_id, query, min_score))
    return 200, _matches(call, memory_id, hits)


def concordance(call: Call, memory_id: int):
    call.require("rec_read")
    query, field = _text(call.body, "query", required=True), _field(call.body)
    ids = _run_lookup(memory_id, lambda: lookup.concordance(call.store, memory_id, query, field))
    records = _records(call, memory_id, ids)
    return 200, {"records": [record_json(records[rid]) for rid in ids if rid in records]}


def export_memory(call: Call, memory_id: int):
    call.require("tm_read")
    call.require("rec_read")  # the file holds every record, as the web download requires too
    fmt = call.params.get("format")
    if fmt not in export.FORMATS:  # missing, empty, repeated (a list) or unknown
        raise bad_request("'format' must be 'felix' or 'tmx'.")
    call.memory(memory_id)
    try:
        if fmt == "felix":
            data, name = export.felix_xml(call.store, memory_id)
        else:
            data, name = export.tmx(call.store, memory_id)
    except export.LanguagesRequired as exc:
        raise ApiError(409, "languages_required",
                       "The memory has no source and target language codes for TMX. "
                       "Set its languages, or download the TMX from the web interface.") from exc
    except NotFound:  # deleted since the check above
        raise _no_memory(memory_id) from None
    return 200, Download(data, name, "application/xml")


def export_all(call: Call):
    call.require("site_admin")
    return 200, Download(export.all_zip(call.store), export.ALL_ZIP_NAME, "application/zip")


# ---------------------------------------------------------------------------- routing

_ID = r"([0-9]{1,18})"

# (path under /api/v1, {method: handler}); the path's ids are passed to the handler as ints.
ROUTES: list[tuple[re.Pattern, dict[str, Callable]]] = [
    (re.compile(r"/info"), {"GET": info}),
    (re.compile(r"/login"), {"POST": login}),
    (re.compile(r"/logout"), {"POST": logout}),
    (re.compile(r"/memories"), {"GET": list_memories, "POST": create_memory}),
    (re.compile(rf"/memories/{_ID}"), {"GET": get_memory, "PATCH": patch_memory, "DELETE": delete_memory}),
    (re.compile(rf"/memories/{_ID}/records"), {"GET": list_records, "POST": add_record}),
    (re.compile(rf"/memories/{_ID}/records/{_ID}"),
     {"GET": get_record, "PUT": update_record, "DELETE": delete_record}),
    (re.compile(rf"/memories/{_ID}/search"), {"POST": search}),
    (re.compile(rf"/memories/{_ID}/gloss"), {"POST": gloss}),
    (re.compile(rf"/memories/{_ID}/concordance"), {"POST": concordance}),
    (re.compile(rf"/memories/{_ID}/export"), {"GET": export_memory}),
    (re.compile(r"/export/all\.zip"), {"GET": export_all}),
]  # fmt: skip


def route(method: str, path: str) -> tuple[Callable, list[int]]:
    """The handler and path ids for ``path`` under ``/api/v1`` (one trailing slash allowed).
    ``ApiError`` 404 for an unknown path, 405 ``bad_request`` for a wrong method."""
    trimmed = path[:-1] if path.endswith("/") and len(path) > 1 else path
    for pattern, methods in ROUTES:
        match = pattern.fullmatch(trimmed)
        if match:
            handler = methods.get("GET" if method == "HEAD" else method)
            if handler is None:
                raise ApiError(405, "bad_request", f"{method} is not allowed here; use {', '.join(methods)}.")
            return handler, [int(g) for g in match.groups()]
    raise not_found(f"There is no API v1 endpoint {path}.")


def _bearer_token() -> str | None:
    """The token of ``Authorization: Bearer <token>``; None without the header. Any other
    ``Authorization`` value is 401, like an unknown token."""
    header = cherrypy.serving.request.headers.get("Authorization")
    if header is None:
        return None
    scheme, _, token = header.strip().partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise auth.Unauthenticated
    return token.strip()


def _send(status: int, body: bytes) -> bytes:
    response = cherrypy.serving.response
    response.status = status
    response.headers["Content-Type"] = JSON_TYPE
    response.headers["Cache-Control"] = "no-store"
    return body


def _send_download(download: Download) -> bytes:
    response = cherrypy.serving.response
    response.status = 200
    response.headers["Cache-Control"] = "no-store"
    export.download_headers(response.headers, download.filename, download.content_type)
    return download.data


def _error(error: ApiError) -> bytes:
    if error.status == 405:
        allowed = error.message.rsplit("use ", 1)[-1].rstrip(".")
        cherrypy.serving.response.headers["Allow"] = allowed
    return _send(error.status, error_body(error.code, error.message))


def dispatch(state, path: str, params: dict) -> bytes:
    """Handle one request under ``/api/v1``: the single entry point of every v1 route."""
    request = cherrypy.serving.request
    try:
        from memoryserves.app import import_failed_api_error  # app imports this module

        failed = import_failed_api_error(state, request.method, "/api/v1" + path)  # C8, step 06
        if failed is not None:
            status, body = failed
            raise ApiError(status, body["error"]["code"], body["error"]["message"])
        handler, ids = route(request.method, path)
        user = token = None
        if handler is not info:
            token = _bearer_token()
            if token is not None:
                user = state.tokens.lookup(token)
                if user is None:
                    raise auth.Unauthenticated
        status, body = handler(Call(state, user, token, params), *ids)
        if isinstance(body, Download):
            return _send_download(body)
        return _send(status, b"" if body is None else _dumps(body))
    except ApiError as error:
        return _error(error)
    except auth.Unauthenticated:
        return _error(ApiError(401, "unauthenticated", UNAUTHENTICATED))
    except auth.Forbidden as exc:
        return _error(ApiError(403, "forbidden", f"Not authorized for privilege {exc.priv}."))
    except Exception:  # a ValueError included: input is validated above, so it is a fault

        logger.exception("API error: %s %s", request.method, request.path_info)
        return _error(ApiError(500, "internal", INTERNAL))


def gone() -> bytes:
    return _error(ApiError(410, "gone", GONE_MESSAGE))


class ApiRoot:
    """Mounted at ``/api``: v1 under ``/api/v1/``, 410 for every other ``/api/`` path.

    Holds the ``AppState`` only: ``state.store`` and ``state.tokens`` are read per request,
    because step 06 replaces them at runtime (retry import) and the store may be None.
    """

    def __init__(self, state):
        self.state = state

    @cherrypy.expose
    def default(self, *path, **params):
        if path and path[0] == "v1":
            sub = "/" + "/".join(path[1:])
            if len(path) > 1 and cherrypy.serving.request.path_info.endswith("/"):
                sub += "/"
            return dispatch(self.state, sub, params)
        return gone()

    @cherrypy.expose
    def index(self, **params):
        return gone()


class GoneRoot:
    """Mounted at ``/jsonapi``: 2.x's JSON API, gone."""

    @cherrypy.expose
    def default(self, *path, **params):
        return gone()

    @cherrypy.expose
    def index(self, **params):
        return gone()


_ERROR_CODES = {400: "bad_request", 401: "unauthenticated", 403: "forbidden", 404: "not_found", 410: "gone"}


def json_error_page(status, message, traceback, version) -> bytes:
    """``error_page.default`` under ``/api`` and ``/jsonapi``: errors CherryPy raises itself
    (before or around the handler) are JSON too, never HTML."""
    code = int(str(status).split()[0])
    cherrypy.serving.response.headers["Content-Type"] = JSON_TYPE
    if code >= 500:
        return error_body("internal", INTERNAL)
    return error_body(_ERROR_CODES.get(code, "bad_request"), str(message))


def json_error_response() -> None:
    """``request.error_response`` under ``/api``: an exception that escapes the entry point is a
    JSON 500. CherryPy logs the traceback; the client never sees it."""
    _send(500, b"")
    cherrypy.serving.response.body = error_body("internal", INTERNAL)


def api_config() -> dict:
    """CherryPy configuration of ``/api`` and ``/jsonapi``: the body is read raw (JSON only),
    errors are JSON, no sessions or CSRF (those belong to the web UI's application)."""
    from memoryserves.app import SERVER_HEADER

    return {
        "/": {
            "request.process_request_body": False,
            "request.show_tracebacks": False,
            "tools.trailing_slash.on": False,
            "request.error_response": json_error_response,
            "error_page.default": json_error_page,
            "response.headers.server": SERVER_HEADER,
        }
    }
