"""Search, gloss and concordance over a memory's match cache (contract C5, step 07).

Each function takes the raw query, normalizes it as the store normalizes records, and returns
record ids (with scores) in the order C5 gives. The results are exactly those of a full scan
with ``matching.score`` / ``matching.subscore``; the prefilters only skip records that can't
reach ``min_score``:

- **search** groups records by length (``Store.match_buckets``). ``edist_score`` is 0.0 when
  the length difference alone exceeds the edit budget ``maxdiff``, so whole groups are skipped,
  and within a group (where ``maxdiff`` is fixed) rapidfuzz computes every distance with that
  cutoff in one C++ batch. The score of a distance within the cutoff is ``matching``'s own
  formula.
- **gloss** walks the groups longest first, so it can stop once ``max_results`` entries are
  found. An entry of length ``L`` matches with at most ``k`` edits, where ``k`` is the most
  ``min_score`` allows at that length. Split into ``k + 1`` pieces, at least one piece must then
  occur unchanged in the query (each edit touches at most one piece), so an entry with no piece
  in the query is skipped without running ``subscore``. Each edit also spoils at most two of the
  entry's ``L - 1`` bigrams, so an entry with fewer than ``L - 1 - 2k`` bigrams found in the
  query is skipped too (the q-gram lemma). So is an entry longer than the query by more than
  ``k``.

Text with supplementary-plane characters (two UTF-16 units each, where Python counts one) goes
through ``matching`` directly, which counts as Felix does.
"""

import heapq

from rapidfuzz import process
from rapidfuzz.distance import Levenshtein

from memoryserves import matching
from memoryserves.matching import _compute_score
from memoryserves.settings import MAX_NUM_RESULTS
from memoryserves.store import utf16_len

__all__ = ["concordance", "gloss", "search"]

FIELDS = ("source", "trans")


def _plain(text: str) -> bool:
    return text.isascii() or max(text) < "\U00010000"


def search(store, memory_id: int, query: str, field: str, min_score: float,
           limit: int = MAX_NUM_RESULTS) -> list[tuple[int, float]]:  # fmt: skip
    """``(record id, score)`` of the records whose ``field`` scores at least ``min_score``
    against ``query``: the best ``limit``, by score descending, then id ascending."""
    buckets = store.match_buckets(memory_id, field)  # NotFound first, even for an empty query
    q = store.normalize(query)
    if not q:
        return []
    q_len = utf16_len(q)
    q_plain = _plain(q)
    hits: list[tuple[int, float]] = []
    for length, (ids, cmps) in buckets.plain.items():
        longer, shorter = max(q_len, length), min(q_len, length)
        maxdiff = longer - int(float(longer) * min_score)  # as matching.score computes it
        if longer - shorter > maxdiff:
            continue
        if q_plain:
            for _, distance, i in process.extract(
                q, cmps, scorer=Levenshtein.distance, score_cutoff=maxdiff, limit=None
            ):
                score = _compute_score(longer, distance)
                if score >= min_score:
                    hits.append((ids[i], score))
        else:
            hits.extend(_scored(zip(ids, cmps, strict=True), q, min_score))
    hits.extend(_scored(((rid, cmp) for rid, cmp, _ in buckets.astral), q, min_score))
    return heapq.nsmallest(limit, hits, key=lambda hit: (-hit[1], hit[0]))


def _scored(entries, q: str, min_score: float):
    for record_id, cmp in entries:
        score = matching.score(q, cmp, min_score)
        if score >= min_score:
            yield record_id, score


def _max_edits(length: int, min_score: float) -> int:
    """The most edits an entry of ``length`` units can need and still subscore ``min_score``
    (-1 if none can)."""
    edits = min(length, int(length * (1 - min_score)) + 1)
    while edits >= 0 and _compute_score(length, edits) < min_score:
        edits -= 1
    return edits


def _pieces(text: str, count: int) -> list[str]:
    size, extra = divmod(len(text), count)
    pieces, start = [], 0
    for i in range(count):
        end = start + size + (1 if i < extra else 0)
        pieces.append(text[start:end])
        start = end
    return pieces


def gloss(store, memory_id: int, query: str, min_score: float,
          limit: int = MAX_NUM_RESULTS) -> list[tuple[int, float]]:  # fmt: skip
    """``(record id, subscore)`` of the entries whose normalized source occurs in ``query``
    with ``subscore >= min_score`` (at 1.0: as a substring). Longest source (in UTF-16 units)
    first, then id ascending; the first ``limit``."""
    buckets = store.match_buckets(memory_id, "source")
    q = store.normalize(query)
    if not q:
        return []
    q_len = utf16_len(q)
    q_plain = _plain(q)
    groups: dict[int, list] = {}
    for length, (ids, cmps) in buckets.plain.items():
        groups.setdefault(length, []).append((ids, cmps, True))
    for record_id, cmp, length in buckets.astral:
        groups.setdefault(length, []).append(((record_id,), (cmp,), False))

    q_bigrams = {q[i : i + 2] for i in range(len(q) - 1)}
    found: list[tuple[int, float]] = []
    for length in sorted(groups, reverse=True):
        if length == 0:
            continue
        edits = _max_edits(length, min_score)
        if edits < 0 or length - q_len > edits:
            continue
        hits = []
        for ids, cmps, plain in groups[length]:
            if plain and q_plain and edits == 0:
                hits.extend((rid, 1.0) for rid, cmp in zip(ids, cmps, strict=True) if cmp in q)
                continue
            filtered = plain and q_plain and edits + 1 <= length
            needed = length - 1 - 2 * edits  # q-gram lemma: bigrams an alignment leaves intact
            for rid, cmp in zip(ids, cmps, strict=True):
                if filtered:
                    if not any(piece in q for piece in _pieces(cmp, edits + 1)):
                        continue
                    if needed > 0 and sum(cmp[i : i + 2] in q_bigrams for i in range(length - 1)) < needed:
                        continue
                score = matching.subscore(cmp, q, min_score)
                if score >= min_score:
                    hits.append((rid, score))
        hits.sort()
        found.extend(hits)
        if len(found) >= limit:
            break
    return found[:limit]


def concordance(store, memory_id: int, query: str, field: str, limit: int = MAX_NUM_RESULTS) -> list[int]:
    """Ids of the first ``limit`` records (by id) whose normalized ``field`` contains the
    normalized ``query``."""
    entries = store.match_entries(memory_id)
    q = store.normalize(query)
    if not q:
        return []
    column = FIELDS.index(field) + 1
    found = []
    for entry in entries:
        if q in entry[column]:
            found.append(entry[0])
            if len(found) >= limit:
                break
    return found
