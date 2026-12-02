import pytest

AWAITING_PORT = "2.x test awaiting port"


def pytest_collection_modifyitems(config, items):
    skip = pytest.mark.skip(reason=AWAITING_PORT)
    for item in items:
        if item.get_closest_marker("legacy_port"):
            item.add_marker(skip)
