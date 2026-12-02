import pytest

from memoryserves.store import Store

AWAITING_PORT = "2.x test awaiting port"


def pytest_collection_modifyitems(config, items):
    skip = pytest.mark.skip(reason=AWAITING_PORT)
    for item in items:
        if item.get_closest_marker("legacy_port"):
            item.add_marker(skip)


@pytest.fixture
def store(tmp_path):
    """An empty Store in ``tmp_path`` (contract C1)."""
    opened = Store.open(tmp_path / "memoryserves.db")
    yield opened
    opened.close()
