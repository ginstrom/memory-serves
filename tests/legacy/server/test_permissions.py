#!/usr/bin/env python
"""
2.x permission tests. ``TestGetUserRole`` and ``TestUserHasPriv`` were ported in step 04 to
``memoryserves.auth`` (``TokenStore``, ``role_for``, ``has_priv``). ``TestRequiresPriv`` (the 2.x
API handlers' privilege decorator) became ``tests/test_api_v1.py::test_each_route_checks_its_privilege``
in step 07.
"""

import unittest

from memoryserves import auth


class TestGetUserRole:
    def test_None(self, store):
        token = "foo"
        role = auth.role_for(auth.TokenStore(store).lookup(token))
        assert role == "anon", role

    def test_admin(self, store):
        user = store.create_user("Joe", "admin", auth.hash_password("secret"))
        tokens = auth.TokenStore(store)
        token = tokens.issue(user)
        role = auth.role_for(tokens.lookup(token))
        assert role == "admin", role

class TestUserHasPriv(unittest.TestCase):
    def test_False(self):
        prefs = dict(anon=dict(tm_create=False))
        assert not auth.has_priv("anon", "tm_create", prefs)
    def test_True(self):
        prefs = dict(anon=dict(tm_create=True))
        assert auth.has_priv("anon", "tm_create", prefs)
    def test_False_anon(self):
        prefs = dict(anon=dict(tm_create=False), admin=dict(tm_create=True))
        assert not auth.has_priv("anon", "tm_create", prefs)
    def test_True_admin(self):
        prefs = dict(anon=dict(tm_create=False), admin=dict(tm_create=True))
        assert auth.has_priv("admin", "tm_create", prefs)
