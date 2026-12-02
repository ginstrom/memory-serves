"""Collection support for the not-yet-ported 2.x tests.

The 2.x tests import the 2.x modules (``memoryserves_2x``) and a few Python 2 era packages that
are not installed. Until a step ports a module, its tests only need to be collectable, so those
imports are answered with inert placeholders. Placeholders are served only for names that cannot
be imported for real. A step that ports a module changes the test's import to the real
``memoryserves`` module and removes its ``legacy_port`` marker.
"""

import importlib.abc
import importlib.machinery
import sys
import types

PLACEHOLDER_ROOTS = ("memoryserves_2x", "edist", "normalizer", "lxml", "sqlalchemy", "wx")


class Placeholder:
    """Accepts any attribute, call, subscript or use as a base class or decorator."""

    def __init__(self, name):
        self._name = name

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        return Placeholder(f"{self._name}.{attr}")

    def __call__(self, *args, **kwargs):
        if len(args) == 1 and not kwargs and callable(args[0]) and not isinstance(args[0], Placeholder):
            return args[0]  # used as a decorator
        return Placeholder(f"{self._name}()")

    def __getitem__(self, key):
        return Placeholder(f"{self._name}[{key!r}]")

    def __mro_entries__(self, bases):
        return (object,)

    def __repr__(self):
        return f"<placeholder {self._name}>"


class PlaceholderModule(types.ModuleType):
    def __init__(self, name):
        super().__init__(name)
        self.__path__ = []  # lets submodules import, as for a package

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        return Placeholder(f"{self.__name__}.{attr}")


class PlaceholderFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Last on ``sys.meta_path``, so it only answers when the real import found nothing."""

    def find_spec(self, fullname, path=None, target=None):
        if fullname.partition(".")[0] not in PLACEHOLDER_ROOTS:
            return None
        return importlib.machinery.ModuleSpec(fullname, self, is_package=True)

    def create_module(self, spec):
        return PlaceholderModule(spec.name)

    def exec_module(self, module):
        pass


if not any(isinstance(f, PlaceholderFinder) for f in sys.meta_path):
    sys.meta_path.append(PlaceholderFinder())
