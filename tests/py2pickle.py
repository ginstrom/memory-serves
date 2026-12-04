"""Write pickles the way Python 2.7's ``cPickle`` wrote them (test helper for step 06).

Python 3's ``pickle`` can't produce some opcodes Python 2 used (a Python 2 ``str`` is
``SHORT_BINSTRING``/``BINSTRING``; Python 3 pickles ``bytes`` as a ``_codecs.encode`` call), so
these writers emit the opcode streams directly. They cover only the types Memory Serves 2.x
saved, and follow ``Modules/cPickle.c`` of 2.7 for them:

- ``dumps2`` is ``cPickle.Pickler(out, protocol=2)`` with ``fast = True`` (``dataloader.do_save``):
  no memo; dicts and lists filled in batches of up to 1000 items (``SETITEMS``/``APPENDS``, or
  ``SETITEM``/``APPEND`` for a batch of one); short tuples with ``TUPLE1``-``TUPLE3``.
- ``dumps0`` is ``cPickle.dump(obj, stream)`` (protocol 0, memo on), used by
  ``settings.serialize_prefs``. ``text_mode=True`` applies what Windows text mode (``open(f, "w")``)
  did to it: every ``\\n`` written as ``\\r\\n``.

Python values stand for Python 2 ones: ``bytes`` is a 2.x ``str``, ``str`` is ``unicode``
(encoded as UTF-8 with ``surrogatepass``, as a 2.x narrow build did), ``Py2Datetime`` and
``Py2Record`` are ``datetime.datetime`` and ``model.MemoryRecord``.

These are stand-ins: the committed fixtures under ``fixtures/legacy/v2-pickle*`` are the real
output of Python 2.7 and are what show that the importer reads what 2.x actually wrote.
"""

import datetime
import struct
from dataclasses import dataclass, field
from typing import Any

BATCHSIZE = 1000


@dataclass
class Py2Record:
    """A 2.x ``model.MemoryRecord``: pickled as NEWOBJ + BUILD with ``(None, state)``."""

    state: dict
    module: str = "model"


@dataclass
class Py2Global:
    """A reference to ``module.name`` called with ``args`` (``REDUCE``)."""

    module: str
    name: str
    args: tuple = field(default_factory=tuple)


def _datetime_state(value: datetime.datetime) -> bytes:
    """2.x ``datetime.__reduce__`` state: the 10-byte basestate string."""
    return bytes([
        value.year >> 8, value.year & 0xFF, value.month, value.day, value.hour, value.minute,
        value.second, (value.microsecond >> 16) & 0xFF, (value.microsecond >> 8) & 0xFF,
        value.microsecond & 0xFF,
    ])  # fmt: skip


def _date_state(value: datetime.date) -> bytes:
    return bytes([value.year >> 8, value.year & 0xFF, value.month, value.day])


# ---------------------------------------------------------------------------- protocol 2


def dumps2(obj: Any) -> bytes:
    out = bytearray(b"\x80\x02")
    _save2(out, obj)
    out += b"."
    return bytes(out)


def _global(out: bytearray, module: str, name: str) -> None:
    out += b"c" + module.encode("ascii") + b"\n" + name.encode("ascii") + b"\n"


def _save2(out: bytearray, obj: Any) -> None:
    if obj is None:
        out += b"N"
    elif obj is True:
        out += b"\x88"
    elif obj is False:
        out += b"\x89"
    elif isinstance(obj, int):
        if 0 <= obj < 256:
            out += b"K" + bytes([obj])
        elif 0 <= obj < 65536:
            out += b"M" + struct.pack("<H", obj)
        else:
            out += b"J" + struct.pack("<i", obj)
    elif isinstance(obj, float):
        out += b"G" + struct.pack(">d", obj)
    elif isinstance(obj, bytes):
        if len(obj) < 256:
            out += b"U" + bytes([len(obj)]) + obj
        else:
            out += b"T" + struct.pack("<i", len(obj)) + obj
    elif isinstance(obj, str):
        data = obj.encode("utf-8", "surrogatepass")
        out += b"X" + struct.pack("<I", len(data)) + data
    elif isinstance(obj, tuple):
        if not obj:
            out += b")"
        elif len(obj) <= 3:
            for item in obj:
                _save2(out, item)
            out += {1: b"\x85", 2: b"\x86", 3: b"\x87"}[len(obj)]
        else:
            out += b"("
            for item in obj:
                _save2(out, item)
            out += b"t"
    elif isinstance(obj, list):
        out += b"]"
        _batch(out, [(item,) for item in obj], b"a", b"e")
    elif isinstance(obj, dict):
        out += b"}"
        _batch(out, list(obj.items()), b"s", b"u")
    elif isinstance(obj, datetime.datetime):
        _global(out, "datetime", "datetime")
        _save2(out, (_datetime_state(obj),))
        out += b"R"
    elif isinstance(obj, datetime.date):
        _global(out, "datetime", "date")
        _save2(out, (_date_state(obj),))
        out += b"R"
    elif isinstance(obj, Py2Record):
        _global(out, obj.module, "MemoryRecord")
        out += b")\x81"  # copy_reg.__newobj__(cls) with no extra args -> NEWOBJ
        _save2(out, (None, obj.state))
        out += b"b"
    elif isinstance(obj, Py2Global):
        _global(out, obj.module, obj.name)
        _save2(out, obj.args)
        out += b"R"
    else:
        raise TypeError(f"no 2.x pickling for {type(obj).__name__}")


def _batch(out: bytearray, items: list[tuple], one: bytes, many: bytes) -> None:
    for start in range(0, len(items), BATCHSIZE):
        batch = items[start:start + BATCHSIZE]
        if len(batch) == 1:
            for part in batch[0]:
                _save2(out, part)
            out += one
        else:
            out += b"("
            for item in batch:
                for part in item:
                    _save2(out, part)
            out += many


# ---------------------------------------------------------------------------- protocol 0


def dumps0(obj: Any, *, text_mode: bool = False) -> bytes:
    out = bytearray()
    memo: dict = {}
    _save0(out, obj, memo)
    out += b"."
    data = bytes(out)
    return data.replace(b"\n", b"\r\n") if text_mode else data


def _memoize(out: bytearray, memo: dict, key) -> None:
    memo[key] = len(memo)
    out += b"p" + str(memo[key]).encode("ascii") + b"\n"


def _save0(out: bytearray, obj: Any, memo: dict) -> None:
    # 2.x memoized strings by identity; equal literals were interned, so equal values stand in.
    key = (type(obj), obj) if isinstance(obj, bytes | str) else ("id", id(obj))
    if isinstance(obj, bytes | str | dict | list) and key in memo:
        out += b"g" + str(memo[key]).encode("ascii") + b"\n"
        return
    if obj is None:
        out += b"N"
    elif obj is True or obj is False:
        out += b"I01\n" if obj else b"I00\n"
    elif isinstance(obj, int):
        out += b"I" + str(obj).encode("ascii") + b"\n"
    elif isinstance(obj, bytes):
        out += b"S" + _py2_repr(obj) + b"\n"
        _memoize(out, memo, key)
    elif isinstance(obj, str):
        escaped = obj.replace("\\", "\\u005c").replace("\n", "\\u000a")
        out += b"V" + escaped.encode("raw-unicode-escape") + b"\n"
        _memoize(out, memo, key)
    elif isinstance(obj, dict):
        out += b"(d"
        _memoize(out, memo, key)
        for k, v in obj.items():
            _save0(out, k, memo)
            _save0(out, v, memo)
            out += b"s"
    elif isinstance(obj, list):
        out += b"(l"
        _memoize(out, memo, key)
        for item in obj:
            _save0(out, item, memo)
            out += b"a"
    else:
        raise TypeError(f"no 2.x protocol 0 pickling for {type(obj).__name__}")


def _py2_repr(data: bytes) -> bytes:
    """2.x ``repr(str)``: single quotes unless the text has one and no double quote."""
    quote = b'"' if b"'" in data and b'"' not in data else b"'"
    out = bytearray(quote)
    for byte in data:
        char = bytes([byte])
        if char == quote or char == b"\\":
            out += b"\\" + char
        elif char == b"\t":
            out += b"\\t"
        elif char == b"\n":
            out += b"\\n"
        elif char == b"\r":
            out += b"\\r"
        elif byte < 32 or byte >= 127:
            out += b"\\x%02x" % byte
        else:
            out += char
    out += quote
    return bytes(out)
