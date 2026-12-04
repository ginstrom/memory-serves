# -*- coding: utf-8 -*-
"""Make the ``v2-pickle`` and ``v2-pickle-onetrans`` fixtures with **Python 2.7** (run once).

Usage (Python 2.7, on the test VM)::

    python make_v2_pickles.py <MemoryServes source folder> <output folder>

``<MemoryServes source folder>`` is a copy of this repository's ``legacy/MemoryServes``. The
script imports 2.1.3's own ``settings``, ``model`` and ``dataloader`` modules from it, fills
``model.Data`` with the values below, and saves them with 2.1.3's ``dataloader.do_save``
(``cPickle`` protocol 2, ``fast = True``) and ``settings.serialize_prefs`` (``cPickle``
protocol 0, Windows text mode). Each output folder gets ``data.pk`` and ``prefs.pickle``.

2.1.3 imports some third-party modules that the archive doesn't include (``sqlalchemy``,
``winpaths``, ``normalizer``, ``win32api``). If one can't be imported, a stub stands in for it.
The stubs don't change what is pickled except ``source_cmp``/``trans_cmp`` (the stub normalizer
returns the text unchanged), which the 3.0 importer ignores. The script says which stubs it used.

The values are the ones ``tests/test_legacy_import.py`` (``dataset()`` and ``prefs()``) expects;
keep the two in step. This file is Python 2 code: it is never run by the 3.x test suite.
"""

from __future__ import print_function

import datetime
import hashlib
import imp
import logging
import os
import sys

T1 = datetime.datetime(2010, 4, 5, 9, 30, 15, 250000)
T2 = datetime.datetime(2011, 12, 31, 23, 59, 59)
T3 = datetime.datetime(2012, 7, 1, 0, 0, 1)
PASSWORDS = [(u"admin", u"admin-pass"), (u"taro", u"taro-pass"), (u"guest", u"guest-pass")]
# What the prefs name as data_folder: a folder no machine has (tests never look outside tmp_path).
ABSENT_2X_FOLDER = u"C:\\memoryserves-2x-fixture\\no-such-folder\\data"
PRIVILEGES = "site_admin tm_create tm_read tm_update tm_delete rec_create rec_read rec_update rec_delete".split()


# ---------------------------------------------------------------------------- stubs


class _Anything(object):
    """Any SQLAlchemy name 2.x imports: callable, and its calls return more of the same."""

    def __init__(self, *args, **kwargs):
        pass

    def __call__(self, *args, **kwargs):
        return _Anything()

    def __getattr__(self, name):
        return _Anything()


def _stub_module(name, **attrs):
    module = imp.new_module(name)
    module.__dict__.update(attrs)
    return module


class _StubPackage(object):
    """A module whose every attribute is ``_Anything`` (``from sqlalchemy import X``)."""

    def __init__(self, name):
        self.__name__ = name
        self.__path__ = []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Anything


def _identity(text):
    return text


STUBBED = []


def install_stubs():
    def missing(name):
        try:
            __import__(name)
            return False
        except ImportError:
            return True

    if missing("sqlalchemy"):
        for name in ("sqlalchemy", "sqlalchemy.types", "sqlalchemy.orm"):
            sys.modules[name] = _StubPackage(name)
        STUBBED.append("sqlalchemy")
    if missing("winpaths"):
        sys.modules["winpaths"] = _stub_module(
            "winpaths",
            get_common_appdata=lambda: os.environ.get("ProgramData", u"C:\\ProgramData"),
            get_local_appdata=lambda: os.environ.get("LOCALAPPDATA", u"C:\\"),
        )
        STUBBED.append("winpaths")
    if missing("normalizer"):
        sys.modules["normalizer"] = _stub_module(
            "normalizer", strip=_identity, normalize_width=_identity, normalize_kana=_identity
        )
        STUBBED.append("normalizer")
    if missing("win32api"):
        sys.modules["win32api"] = _stub_module("win32api", GetUserName=lambda: "Default")
        STUBBED.append("win32api")


# ---------------------------------------------------------------------------- the data


def md5_hex(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def make_record(model, rid, memory_id, source, trans, **fields):
    values = dict(context=u"", date_created=T1, last_modified=T2, reliability=0, validated=False, ref_count=0,
                  created_by=u"taro", modified_by=u"taro", id=rid, memory_id=memory_id)
    values.update(fields)
    return model.MemoryRecord(source, trans, **values)


def make_memory(rid, name, memtype, records, make_key, **fields):
    mem = dict(name=name, memtype=memtype, creator=u"admin", created_on=T1, client=u"ACME",
               source_language=u"Japanese", target_language=u"English", notes=u"", modified_by=u"admin",
               modified_on=T2, normalize_case=True, normalize_width=True, normalize_hira=True, id=rid)
    mem.update(fields)
    mem["records"] = dict((make_key(r), r) for r in records)
    return mem


def fill_data(model, one_trans):
    """``model.Data`` as 2.x had it: two memories, one glossary, three users and a log."""
    make_key = model.make_key_source if one_trans else model.make_key_both

    rec1 = make_record(model, 1, 1, u"\u65e5\u672c\u8a9e\u306e\u30c6\u30ad\u30b9\u30c8", u"Japanese text",
                       context=u"ctx", reliability=7, validated=True, ref_count=3)
    rec2 = make_record(model, 2, 1, u"\uff8a\uff9d\uff76\uff78 and \uff26\uff35\uff2c\uff2c", u"half and full",
                       date_created=T3, last_modified=T3)
    # No ``context = None`` here: 2.x's own MemoryRecord.__setstate__ calls __init__, whose
    # make_unicode(None) raises TypeError, so 2.x could not load a data.pk holding one. The
    # importer's handling of None is tested on the stand-in pickle only.
    rec3 = make_record(model, 3, 1, u"\U0002000b astral", u"astral \U0002000b", modified_by=u"caf\xe9")
    rec3.created_by = "bytes-user"  # a byte str field
    rec4 = make_record(model, 4, 2, u"spam", u"eggs", reliability=12)
    rec9 = make_record(model, 9, 5, u"\u7528\u8a9e", u"term")
    rec9.validated = "False"

    memories = {
        1: make_memory(1, u"\u65e5\u672c\u8a9e TM", u"m", [rec1, rec2, rec3], make_key),
        2: make_memory(2, "Byte name", u"m", [rec4], make_key, notes=None),
        5: make_memory(5, u"Glossary", u"g", [rec9], make_key),
    }
    model.Data.memories = dict((k, model.TranslationMemory(m)) for k, m in memories.items())

    roles = {u"admin": u"admin", u"taro": u"user", u"guest": u"superuser"}
    ids = {u"admin": 1, u"taro": 2, u"guest": 4}
    ips = {u"admin": u"", u"taro": u"192.168.0.5", u"guest": u""}
    model.Data.users = {}
    for name, password in PASSWORDS:
        user = model.User(name=name, role=roles[name], password=password, ip=ips[name], id=ids[name])
        model.Data.users[ids[name]] = model.user2d(user)
        assert model.Data.users[ids[name]]["password"] == md5_hex(password)

    model.Data.log = [
        dict(message=u"User 'admin' logged in", severity=u"info", user=u"admin", when=T1),
        dict(message="Byte message", severity=u"warn", user=u"", when=T2),
    ]
    model.Data.next_id = 10


def prefs(settings, one_trans):
    values = settings.get_default_prefs()
    privs = dict((role, dict((p, True) for p in PRIVILEGES)) for role in ("admin", "guest", "anon"))
    privs["anon"] = dict((p, p in ("tm_read", "rec_read")) for p in PRIVILEGES)
    del privs["guest"]["rec_delete"]  # a privilege 2.x never stored
    values.update(normalize_case=False, normalize_hira=True, normalize_width=False, show_systray_icon=False,
                  one_trans_per_source=one_trans, data_folder=ABSENT_2X_FOLDER, user_privs=privs)
    return values


# ---------------------------------------------------------------------------- main


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    if sys.version_info[:2] != (2, 7):
        print("Run this with Python 2.7.", file=sys.stderr)
        return 2
    source, out = os.path.abspath(argv[1]), os.path.abspath(argv[2])
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    install_stubs()
    sys.path.insert(0, source)
    import settings
    import model
    import dataloader

    import cPickle

    print("Python", sys.version.split()[0], "| 2.x modules from", os.path.dirname(model.__file__))
    print("Stubbed modules:", ", ".join(STUBBED) or "none")
    print("MemoryRecord is pickled as %s.%s" % (model.MemoryRecord.__module__, model.MemoryRecord.__name__))

    for name, one_trans in (("v2-pickle", False), ("v2-pickle-onetrans", True)):
        folder = os.path.join(out, name)
        if os.path.exists(os.path.join(folder, "data.pk")):
            print("%s already exists; delete it to remake it." % folder, file=sys.stderr)
            return 1
        if not os.path.isdir(folder):
            os.makedirs(folder)
        settings.Settings.PREFERENCES = settings.get_default_prefs()
        settings.Settings.PREFERENCES["data_folder"] = folder  # where do_save writes data.pk
        fill_data(model, one_trans)
        dataloader.do_save()  # logs (and swallows) any exception, so check the file below
        data_pk = os.path.join(folder, "data.pk")
        if not os.path.exists(data_pk):
            print("dataloader.do_save did not write %s" % data_pk, file=sys.stderr)
            return 1
        settings._get_prefs_filename = lambda folder=folder: os.path.join(folder, "prefs.pickle")
        settings.serialize_prefs(prefs(settings, one_trans))

        with open(data_pk, "rb") as f:
            data = cPickle.load(f)
        with open(os.path.join(folder, "prefs.pickle"), "r") as f:
            saved_prefs = cPickle.load(f)
        mems = data["memories"]
        print("%s: %d memories (%d glossaries), %d records, %d users, %d log entries, one_trans_per_source=%s" % (
            name, len(mems), sum(1 for m in mems.values() if m["memtype"] == u"g"),
            sum(len(m["records"]) for m in mems.values()), len(data["users"]), len(data["log"]),
            saved_prefs["one_trans_per_source"]))
        for filename in ("data.pk", "prefs.pickle"):
            path = os.path.join(folder, filename)
            with open(path, "rb") as f:
                content = f.read()
            print("  %s  %s/%s (%d bytes)" % (hashlib.sha256(content).hexdigest(), name, filename, len(content)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
