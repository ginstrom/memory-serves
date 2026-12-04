"""memoryserves.lookup: search, gloss and concordance over the match cache (step 07).

The prefilters (length buckets, rapidfuzz batches, the gloss pigeonhole filter) must not change
any result, so every test compares ``lookup`` with a brute-force scan written straight from
contract C5 and ``matching``.
"""

import random

import pytest

from memoryserves import lookup, matching

MAX = 20
ASTRAL = "\U00020b9f\U0001f600"  # supplementary-plane characters: two UTF-16 units each

EN = ("the", "printer", "paper", "tray", "is", "empty", "please", "load", "a", "new", "cartridge",
      "error", "code", "Settings", "network", "connection", "failed", "Retry", "user", "manual")
JA = ("プリンター", "の", "用紙", "トレイ", "が", "空です", "新しい", "カートリッジ", "を", "入れて",
      "ください", "エラー", "ｺｰﾄﾞ", "設定", "ネットワーク", "接続", "に", "失敗しました", "ひらがな", "ＡＢＣ")  # fmt: skip


def units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def norm(text):
    return matching.normalize(text, case=True, width=True, hira=True)


# ---------------------------------------------------------------------------- brute force (C5)


def brute_search(entries, query, field, min_score):
    q = norm(query)
    if not q:
        return []
    col = 1 if field == "source" else 2
    hits = [(e[0], matching.score(q, e[col], min_score)) for e in entries]
    hits = [(rid, s) for rid, s in hits if s >= min_score]
    return sorted(hits, key=lambda h: (-h[1], h[0]))[:MAX]


def brute_gloss(entries, query, min_score):
    # Entries with an empty normalized source never match, even at min_score 0: the documented
    # rule in docs/api/v1.md (gloss), which lookup.gloss follows.
    q = norm(query)
    if not q:
        return []
    hits = [(e[0], units(e[1]), matching.subscore(e[1], q, min_score)) for e in entries if e[1]]
    hits = [h for h in hits if h[2] >= min_score]
    return [(rid, s) for rid, _, s in sorted(hits, key=lambda h: (-h[1], h[0]))[:MAX]]


def brute_concordance(entries, query, field):
    q = norm(query)
    if not q:
        return []
    col = 1 if field == "source" else 2
    return [e[0] for e in sorted(entries) if q in e[col]][:MAX]


# ---------------------------------------------------------------------------- data


def sentence(rng: random.Random, lo=3, hi=60) -> str:
    target = rng.randint(lo, hi)
    words = EN if rng.random() < 0.5 else JA
    sep = " " if words is EN else ""
    text = ""
    while len(text) < target:
        text += (sep if text else "") + rng.choice(words)
    text = text[:target]
    roll = rng.random()
    if roll < 0.05:
        text = f"<b>{text}</b>"
    elif roll < 0.10:
        i = rng.randint(0, len(text))
        text = text[:i] + rng.choice(ASTRAL) + text[i:]
    elif roll < 0.12:
        text += "\ud800"  # a lone surrogate, as Felix's UTF-16 can send
    return text


def term(rng: random.Random) -> str:
    words = EN if rng.random() < 0.5 else JA
    sep = " " if words is EN else ""
    text = sep.join(rng.choice(words) for _ in range(rng.randint(1, 2)))
    if rng.random() < 0.3:  # a misspelling, so fuzzy gloss has something to find
        i = rng.randrange(len(text))
        text = text[:i] + rng.choice("xyzアイ") + text[i + 1 :]
    if rng.random() < 0.05:
        text += rng.choice(ASTRAL)
    return text


def fill(store, memory, texts, rng):
    seen = set()
    for source in texts:
        trans = sentence(rng)
        if (source, trans) not in seen and source and trans:
            seen.add((source, trans))
            store.upsert_record(memory.id, {"source": source, "trans": trans})


@pytest.fixture
def corpus(store):
    rng = random.Random(7)
    memory = store.create_memory({"name": "Main", "memtype": "m"})
    fill(store, memory, [sentence(rng) for _ in range(600)], rng)
    return memory, rng


@pytest.fixture
def glossary(store):
    rng = random.Random(11)
    memory = store.create_memory({"name": "Terms", "memtype": "g"})
    fill(store, memory, [term(rng) for _ in range(600)], rng)
    return memory, rng


# ---------------------------------------------------------------------------- equivalence


@pytest.mark.parametrize("min_score", [0.0, 0.3, 0.5, 0.7, 0.8, 0.95, 1.0])
@pytest.mark.parametrize("field", ["source", "trans"])
def test_search_equals_a_full_scan(store, corpus, min_score, field):
    memory, rng = corpus
    records = store.list_records(memory.id, 0, 10_000)
    queries = [getattr(rng.choice(records), field) for _ in range(15)] + [sentence(rng) for _ in range(15)]
    for query in queries:
        expected = brute_search(store.match_entries(memory.id), query, field, min_score)
        assert lookup.search(store, memory.id, query, field, min_score) == expected, query


@pytest.mark.parametrize("min_score", [0.0, 0.4, 0.6, 0.7, 0.85, 1.0])
def test_gloss_equals_a_full_scan(store, glossary, min_score):
    memory, rng = glossary
    records = store.list_records(memory.id, 0, 10_000)
    queries = [
        " ".join(rng.choice(records).source for _ in range(3)) + " " + sentence(rng) for _ in range(20)
    ] + [sentence(rng, 20, 110) for _ in range(10)]
    for query in queries:
        expected = brute_gloss(store.match_entries(memory.id), query, min_score)
        assert lookup.gloss(store, memory.id, query, min_score) == expected, query


@pytest.mark.parametrize("field", ["source", "trans"])
def test_concordance_equals_a_full_scan(store, corpus, field):
    memory, rng = corpus
    queries = [rng.choice(EN + JA) for _ in range(20)] + ["e", "の", "ｺｰﾄﾞ", "<b>tray</b>"]
    for query in queries:
        expected = brute_concordance(store.match_entries(memory.id), query, field)
        assert lookup.concordance(store, memory.id, query, field) == expected, query


def test_lookups_follow_writes(store, corpus):
    memory, rng = corpus
    records = store.list_records(memory.id, 0, 10_000)
    query = records[0].source
    lookup.search(store, memory.id, query, "source", 0.5)  # build the cache and its buckets
    lookup.gloss(store, memory.id, query, 0.7)
    for record in rng.sample(records, 100):
        roll = rng.random()
        if roll < 0.4:
            store.delete_record(memory.id, record.id)
        elif roll < 0.8:
            try:
                store.update_record(memory.id, record.id, {"source": sentence(rng)})
            except Exception:  # noqa: BLE001, S112 - a rare key clash; skip it
                continue
        else:
            store.upsert_record(memory.id, {"source": query[: len(query) // 2] + sentence(rng, 1, 5), "trans": "x"})
    entries = store.match_entries(memory.id)
    for q in (query, records[1].source, records[2].source):
        assert lookup.search(store, memory.id, q, "source", 0.5) == brute_search(entries, q, "source", 0.5)
        assert lookup.gloss(store, memory.id, q, 0.6) == brute_gloss(entries, q, 0.6)


# ---------------------------------------------------------------------------- behaviors (C5)


def test_search_orders_by_score_then_id_and_caps_at_20(store):
    memory = store.create_memory({"name": "M", "memtype": "m"})
    ids = [store.upsert_record(memory.id, {"source": "spam", "trans": f"t{i}"})[0].id for i in range(25)]
    near = store.upsert_record(memory.id, {"source": "spam!", "trans": "x"})[0].id
    exact = lookup.search(store, memory.id, "spam!", "source", 0.5)
    assert exact[0] == (near, 1.0)
    assert [rid for rid, _ in exact[1:]] == ids[:19]
    assert len(exact) == MAX


def test_gloss_orders_longest_source_first_then_id(store):
    memory = store.create_memory({"name": "G", "memtype": "g"})
    short = store.upsert_record(memory.id, {"source": "ab", "trans": "1"})[0].id
    longer = store.upsert_record(memory.id, {"source": "<i>abcd</i>", "trans": "2"})[0].id
    mid_b = store.upsert_record(memory.id, {"source": "bcd", "trans": "3"})[0].id
    mid_a = store.upsert_record(memory.id, {"source": "abc", "trans": "4"})[0].id
    store.upsert_record(memory.id, {"source": "zzz", "trans": "5"})
    assert lookup.gloss(store, memory.id, "xx abcd yy", 1.0) == [
        (longer, 1.0), (mid_b, 1.0), (mid_a, 1.0), (short, 1.0)
    ]  # fmt: skip


def test_empty_queries_find_nothing(store, corpus):
    memory, _ = corpus
    for query in ("", "<b></b>"):
        assert lookup.search(store, memory.id, query, "source", 0.0) == []
        assert lookup.gloss(store, memory.id, query, 0.0) == []
        assert lookup.concordance(store, memory.id, query, "trans") == []


def test_supplementary_characters_count_as_two_units(store):
    memory = store.create_memory({"name": "M", "memtype": "m"})
    rid = store.upsert_record(memory.id, {"source": "ab\U00020b9f", "trans": "x"})[0].id
    # Felix: "ab" + a surrogate pair is 4 units; "abc" is 2 edits from it, (4 - 2) / 4 = 0.5.
    # Counting code points instead would give (3 - 1) / 3.
    assert lookup.search(store, memory.id, "abc", "source", 0.5) == [(rid, 0.5)]
    assert lookup.search(store, memory.id, "abc", "source", 0.51) == []


def test_gloss_keeps_an_entry_longer_than_the_query_by_exactly_the_edit_budget(store):
    memory = store.create_memory({"name": "G", "memtype": "g"})
    rid = store.upsert_record(memory.id, {"source": "abcd", "trans": "x"})[0].id
    # "abcd" in "abc": one deletion, (4 - 1) / 4 = 0.75, which is all 0.75 allows at length 4.
    assert lookup.gloss(store, memory.id, "abc", 0.75) == [(rid, 0.75)]
    assert lookup.gloss(store, memory.id, "abc", 0.76) == []
