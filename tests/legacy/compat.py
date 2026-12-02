"""Small stand-ins for the nose helpers the 2.x tests used."""

import functools

import pytest


def raises(*exceptions):
    """Decorator equivalent of ``nose.tools.raises``: pass if the test raises one of ``exceptions``."""

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            with pytest.raises(exceptions):
                func(*args, **kwargs)

        return wrapper

    return decorator
