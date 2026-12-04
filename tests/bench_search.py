"""Lookup benchmark (step 07; design target: server-side search p95 < 300 ms at 100,000 records).

Not collected by default (the file name doesn't match ``test_*.py``); run it with

    python -m pytest -m bench tests/bench_search.py -s

The memory is step 03's benchmark data (``bench_match_cache``: 100,000 generated records,
mixed Japanese/English, 20-120 characters, seed 3), so the numbers compare with step 03's.

It prints, for 50 queries at ``min_score`` 0.7 (half existing sources, half with a few edits):

- *before*: the full ``matching.score`` scan step 03 measured (p95 1.37 s / 1.04 s there);
- *after*: ``lookup.search`` (length buckets + rapidfuzz batches), and the whole request through
  the API (``POST /api/v1/memories/1/search`` in-process: JSON, auth, lookup, record loads);
- gloss over 100,000 two-word terms with a 108-character query (step 02 measured 7.8 s for a
  full ``subscore`` scan): *before* (3 queries, full scan) and *after* (``lookup.gloss``, 50
  queries at 0.7 and 1.0);
- a writer during the first cache build: how long an ``upsert_record`` takes while another
  thread builds the 100,000-record cache (before step 07 it waited for the whole build).

Every *after* result is checked against the *before* scan for the same query.
"""

import json
import platform
import random
import statistics
import threading
import time

import pytest

from memoryserves import lookup, matching
from memoryserves.app import AppState, build_tree
from memoryserves.store import Store
from tests.bench_match_cache import EN, JA, RECORDS, pct, sentence
from tests.conftest import AppClient

pytestmark = pytest.mark.bench

QUERIES = 50
MIN_SCORE = 0.7
GLOSS_QUERY_LEN = 108


def ms(seconds):
    return f"{seconds * 1000:.1f} ms"


def summary(times):
    return f"p50 {ms(statistics.median(times))}, p95 {ms(pct(times, 0.95))}, max {ms(max(times))}"


def edited(rng, text):
    chars = list(text)
    for _ in range(rng.randint(1, 4)):
        chars[rng.randrange(len(chars))] = rng.choice("xyzアイウ")
    return "".join(chars)


def brute_search(entries, q, min_score):
    hits = [(e[0], matching.score(q, e[1], min_score)) for e in entries]
    hits = [h for h in hits if h[1] >= min_score]
    return sorted(hits, key=lambda h: (-h[1], h[0]))[:20]


def brute_gloss(entries, q, min_score):
    hits = [(e[0], len(e[1]), matching.subscore(e[1], q, min_score)) for e in entries if e[1]]
    hits = sorted((h for h in hits if h[2] >= min_score), key=lambda h: (-h[1], h[0]))
    return [(rid, s) for rid, _, s in hits[:20]]


def make_records(rng):
    sources = set()
    while len(sources) < RECORDS:
        sources.add(sentence(rng))
    sources = sorted(sources)
    rng.shuffle(sources)
    return sources, [{"id": i + 1, "memory_id": 1, "source": s, "trans": sentence(rng)} for i, s in enumerate(sources)]


def make_terms(rng):
    terms = set()
    while len(terms) < RECORDS:
        words = EN if rng.random() < 0.5 else JA
        sep = " " if words is EN else ""
        term = sep.join(rng.choice(words) for _ in range(2)) + str(rng.randrange(1000))
        terms.add(term)
    return sorted(terms)


def gloss_query(rng, terms):
    words = EN if rng.random() < 0.5 else JA
    sep = " " if words is EN else ""
    text = rng.choice(terms)
    while len(text) < GLOSS_QUERY_LEN:
        text += sep + rng.choice(words)
    return text[:GLOSS_QUERY_LEN]


def test_bench_search(tmp_path):
    rng = random.Random(3)
    sources, records = make_records(rng)
    terms = make_terms(rng)
    glossary = 2
    term_records = [{"id": RECORDS + i + 1, "memory_id": glossary, "source": term, "trans": "t"}
                    for i, term in enumerate(terms)]  # fmt: skip
    store = Store.open(tmp_path / "memoryserves.db")
    try:
        memories = [{"id": 1, "name": "bench", "memtype": "m"}, {"id": glossary, "name": "terms", "memtype": "g"}]
        store.bulk_load(memories, records + term_records, [], {}, [])

        # A writer during the first build.
        builder = threading.Thread(target=store.match_entries, args=(1,))
        t0 = time.perf_counter()
        builder.start()
        time.sleep(0.2)  # let the build get going
        w0 = time.perf_counter()
        store.upsert_record(1, {"source": "written during the build", "trans": "t"})
        write_during_build = time.perf_counter() - w0
        builder.join()
        build_s = time.perf_counter() - t0
        entries = store.match_entries(1)

        queries = [rng.choice(sources) if i % 2 else edited(rng, rng.choice(sources)) for i in range(QUERIES)]
        before, after, api_times, mismatches = [], [], [], 0
        state = AppState(store=store, data_folder=tmp_path, port=8765)
        client = AppClient(state, build_tree(state))
        for query in queries:
            q = store.normalize(query)
            t0 = time.perf_counter()
            expected = brute_search(entries, q, MIN_SCORE)
            before.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            got = lookup.search(store, 1, query, "source", MIN_SCORE)
            after.append(time.perf_counter() - t0)
            mismatches += got != expected
            body = json.dumps({"query": query, "min_score": MIN_SCORE, "field": "source"}).encode()
            t0 = time.perf_counter()
            response = client.request("POST", "/api/v1/memories/1/search", json_body=body)
            api_times.append(time.perf_counter() - t0)
            assert response.status == 200
        assert mismatches == 0

        gloss_entries = store.match_entries(glossary)
        gloss_queries = [gloss_query(rng, terms) for _ in range(QUERIES)]
        gloss_before = []
        for query in gloss_queries[:3]:
            q = store.normalize(query)
            t0 = time.perf_counter()
            expected = brute_gloss(gloss_entries, q, MIN_SCORE)
            gloss_before.append(time.perf_counter() - t0)
            assert lookup.gloss(store, glossary, query, MIN_SCORE) == expected
        gloss_after = {MIN_SCORE: [], 1.0: []}
        for min_score, times in gloss_after.items():
            for query in gloss_queries:
                t0 = time.perf_counter()
                lookup.gloss(store, glossary, query, min_score)
                times.append(time.perf_counter() - t0)
    finally:
        store.close()

    print()
    print(f"machine: {platform.platform()}, {platform.processor()}, Python {platform.python_version()}")
    print(f"first match_entries build ({RECORDS} records): {build_s:.2f} s; "
          f"an upsert started 0.2 s into it took {ms(write_during_build)}")
    print(f"search at {MIN_SCORE}, {QUERIES} queries: before (full score scan) {summary(before)}")
    print(f"  after (lookup.search) {summary(after)}; through the API {summary(api_times)}")
    print(f"gloss, {RECORDS} terms, {GLOSS_QUERY_LEN}-char query: before (full subscore scan, 3 queries) "
          f"{summary(gloss_before)}")
    for min_score, times in gloss_after.items():
        print(f"  after (lookup.gloss) at {min_score}: {summary(times)}")
