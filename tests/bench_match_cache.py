"""Match-cache benchmark (design 6.4). Not collected by default; run it with

    python -m pytest tests/bench_match_cache.py -s

It loads 100,000 generated records (mixed Japanese/English, 20-120 characters) with
``bulk_load``, times the first ``match_entries`` build, then 50 full scans computing
``matching.score(query, source_cmp, 0.7)``, and prints p50/p95 per scan. It also times
``upsert_record`` (new and existing keys) on that memory: the write cost with 100,000 records.
"""

import platform
import random
import statistics
import time

from memoryserves import matching
from memoryserves.store import Store

RECORDS = 100_000
QUERIES = 50
WRITES = 200
MIN_SCORE = 0.7

EN = ("the", "printer", "paper", "tray", "is", "empty", "please", "load", "a", "new", "cartridge",
      "error", "code", "Settings", "network", "connection", "failed", "Retry", "user", "manual")
JA = ("プリンター", "の", "用紙", "トレイ", "が", "空です", "新しい", "カートリッジ", "を", "入れて",
      "ください", "エラー", "コード", "設定", "ネットワーク", "接続", "に", "失敗しました", "ひらがな", "説明書")


def sentence(rng: random.Random) -> str:
    target = rng.randint(20, 120)
    words = EN if rng.random() < 0.5 else JA
    sep = " " if words is EN else ""
    text = ""
    while len(text) < target:
        text += (sep if text else "") + rng.choice(words)
    return text[:target]


def pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, round(q * (len(values) - 1)))]


def test_bench_match_cache(tmp_path):
    rng = random.Random(3)
    sources = set()
    while len(sources) < RECORDS:
        sources.add(sentence(rng))
    sources = sorted(sources)
    rng.shuffle(sources)
    records = [
        {"id": i + 1, "memory_id": 1, "source": s, "trans": sentence(rng)} for i, s in enumerate(sources)
    ]
    store = Store.open(tmp_path / "memoryserves.db")
    try:
        t0 = time.perf_counter()
        store.bulk_load([{"id": 1, "name": "bench", "memtype": "m"}], records, [], {}, [])
        load_s = time.perf_counter() - t0

        t0 = time.perf_counter()
        entries = store.match_entries(1)
        build_s = time.perf_counter() - t0
        assert len(entries) == RECORDS

        queries = [matching.normalize(rng.choice(sources), case=True, width=True, hira=True) for _ in range(QUERIES)]
        scans, hits = [], []
        for query in queries:
            t0 = time.perf_counter()
            n = sum(1 for _, scmp, _ in entries if matching.score(query, scmp, MIN_SCORE) >= MIN_SCORE)
            scans.append(time.perf_counter() - t0)
            hits.append(n)

        new_writes, update_writes = [], []
        for i in range(WRITES):
            t0 = time.perf_counter()
            store.upsert_record(1, {"source": f"bench new {i}", "trans": "t"})
            new_writes.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            store.upsert_record(1, {"source": sources[i], "trans": records[i]["trans"], "reliability": 1})
            update_writes.append(time.perf_counter() - t0)

        snapshot_t0 = time.perf_counter()
        store.match_entries(1)
        snapshot_s = time.perf_counter() - snapshot_t0
    finally:
        store.close()

    def ms(seconds):
        return f"{seconds * 1000:.1f} ms"

    print()
    print(f"machine: {platform.platform()}, {platform.processor()}, Python {platform.python_version()}")
    print(f"bulk_load {RECORDS} records: {load_s:.2f} s")
    print(f"first match_entries build: {build_s:.2f} s")
    print(f"scan (score >= {MIN_SCORE}, {QUERIES} queries): p50 {ms(statistics.median(scans))}, "
          f"p95 {ms(pct(scans, 0.95))}, max {ms(max(scans))}; hits per query median {statistics.median(hits)}")
    print(f"first upsert (builds the key index): {ms(new_writes[0])}")
    print(f"upsert new key: p50 {ms(statistics.median(new_writes))}, p95 {ms(pct(new_writes, 0.95))}")
    print(f"upsert existing key: p50 {ms(statistics.median(update_writes))}, p95 {ms(pct(update_writes, 0.95))}")
    print(f"snapshot rebuild after writes: {ms(snapshot_s)}")
