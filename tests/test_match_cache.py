"""The store's match cache while a cache is being built (step 07, carried from step 03's review).

Building a memory's cache normalizes every record (seconds at 100,000 records). Writers must not
wait for it: a write committed during a build is applied to the cache when the build installs it.
"""

import threading

import pytest

from memoryserves import matching
from memoryserves.store import NotFound

WAIT = 5.0  # seconds; generous, so a slow machine can't make these tests flaky


def cmp_of(text):
    return matching.normalize(text, case=True, width=True, hira=True)


class BlockingBuild:
    """A normalizer that stops the thread building a cache until ``release()``.

    Calls from any other thread (writers updating a cache) go straight through.
    """

    def __init__(self, store):
        self.real = store._normalize
        self.builder: threading.Thread | None = None
        self.started = threading.Event()
        self.go = threading.Event()
        self.calls = 0

    def __call__(self, text):
        if threading.current_thread() is self.builder:
            self.calls += 1
            self.started.set()
            assert self.go.wait(WAIT * 4), "the build was never released"
        return self.real(text)

    def release(self):
        self.go.set()


def start_build(store, memory_id, blocker):
    """Start ``match_entries(memory_id)`` on a thread and wait until it is normalizing."""
    result = {}

    def build():
        try:
            result["entries"] = store.match_entries(memory_id)
        except Exception as exc:  # noqa: BLE001 - checked by the test
            result["error"] = exc

    thread = threading.Thread(target=build, daemon=True)
    blocker.builder = thread
    store._normalize = blocker
    thread.start()
    assert blocker.started.wait(WAIT), "the build didn't start"
    return thread, result


def run_with_timeout(func):
    done = {}

    def work():
        done["value"] = func()

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(WAIT)
    return (not thread.is_alive()), done.get("value")


@pytest.fixture
def two_memories(store):
    first = store.create_memory({"name": "First", "memtype": "m"})
    second = store.create_memory({"name": "Second", "memtype": "m"})
    for i in range(20):
        store.upsert_record(first.id, {"source": f"Source {i}", "trans": f"Trans {i}"})
    return first, second


def test_writers_are_not_stalled_by_a_cache_build(store, two_memories):
    first, second = two_memories
    blocker = BlockingBuild(store)
    builder, result = start_build(store, first.id, blocker)
    try:
        finished, upserted = run_with_timeout(
            lambda: store.upsert_record(first.id, {"source": "Added During", "trans": "Build"})
        )
        assert finished, "a write to the memory being built waited for the build"
        added = upserted[0]
        finished, _ = run_with_timeout(lambda: store.upsert_record(second.id, {"source": "Other", "trans": "Memory"}))
        assert finished, "a write to another memory waited for the build"
        finished, other = run_with_timeout(lambda: store.match_entries(second.id))
        assert finished, "another memory's match_entries waited for the build"
        assert [e[1] for e in other] == ["other"]
    finally:
        blocker.release()
        builder.join(WAIT)
    assert "error" not in result
    entries = store.match_entries(first.id)
    assert (added.id, "added during", "build") in entries
    assert len(entries) == 21
    assert [e[0] for e in entries] == sorted(e[0] for e in entries)


def test_writes_during_a_build_are_applied_to_the_built_cache(store, two_memories):
    first, _ = two_memories
    records = store.list_records(first.id, 0, 100)
    blocker = BlockingBuild(store)
    builder, result = start_build(store, first.id, blocker)
    try:
        store.update_record(first.id, records[0].id, {"source": "Changed"})
        store.delete_record(first.id, records[1].id)
        new, _ = store.upsert_record(first.id, {"source": "New", "trans": "Record"})
    finally:
        blocker.release()
        builder.join(WAIT)
    by_id = {e[0]: e for e in result["entries"]}
    assert by_id[records[0].id] == (records[0].id, "changed", cmp_of(records[0].trans))
    assert records[1].id not in by_id
    assert by_id[new.id] == (new.id, "new", "record")
    assert len(by_id) == 20


def test_concurrent_readers_share_one_build(store, two_memories):
    first, _ = two_memories
    blocker = BlockingBuild(store)
    builder, result = start_build(store, first.id, blocker)
    other = {}
    reader = threading.Thread(target=lambda: other.setdefault("entries", store.match_entries(first.id)))
    reader.start()
    blocker.release()
    builder.join(WAIT)
    reader.join(WAIT)
    assert blocker.calls == 40  # source and trans of 20 records, normalized once
    assert other["entries"] == result["entries"]


def test_a_memory_deleted_during_its_build_gets_no_cache(store, two_memories):
    first, _ = two_memories
    blocker = BlockingBuild(store)
    builder, result = start_build(store, first.id, blocker)
    try:
        store.delete_memory(first.id)
    finally:
        blocker.release()
        builder.join(WAIT)
    assert isinstance(result.get("error"), NotFound)
    assert first.id not in store._caches
    with pytest.raises(NotFound):
        store.match_entries(first.id)


def test_a_settings_change_during_a_build_restarts_it_with_the_new_settings(store, two_memories):
    first, _ = two_memories
    blocker = BlockingBuild(store)
    builder, result = start_build(store, first.id, blocker)
    try:
        store.set_setting("normalize_case", False)
    finally:
        blocker.release()
        builder.join(WAIT)
    assert "error" not in result
    assert min(e[1] for e in result["entries"]) == "Source 0"
    assert store.match_entries(first.id) == result["entries"]
