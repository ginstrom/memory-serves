"""memoryserves.matching against Felix (contract C3).

Three sources of truth, from strongest to weakest:

- fixtures/scoring/vectors.json: Felix's own C++ output (tools/felix_reference).
- tests/felix_reference.py: a line-for-line transcription of that C++, used as the oracle for
  property tests. The vectors check it too.
- The 2.x expectations from legacy/MemoryServes/test/test_edist.py.
"""

import json
import math
import time
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from memoryserves import matching
from tests import felix_reference as ref

VECTORS_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "scoring" / "vectors.json"
VECTORS = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
TOLERANCE = 1e-6
MIN_SCORES = (0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1.0)


def _ids(vectors):
    return [v["name"] for v in vectors]


# ---------------------------------------------------------------------------- vectors file


def test_vectors_have_the_c3_shape():
    assert isinstance(VECTORS, list)
    assert len(VECTORS) >= 60
    keys = {"name", "a", "b", "flags", "normalized_a", "normalized_b", "min_score", "score", "subscore"}
    names = set()
    for v in VECTORS:
        assert set(v) == keys, v.get("name")
        assert isinstance(v["name"], str) and v["name"] not in names
        names.add(v["name"])
        for k in ("a", "b", "normalized_a", "normalized_b"):
            assert isinstance(v[k], str), (v["name"], k)
        assert set(v["flags"]) == {"case", "width", "hira"}
        assert all(isinstance(f, bool) for f in v["flags"].values())
        for k in ("min_score", "score", "subscore"):
            assert isinstance(v[k], (int, float)) and not isinstance(v[k], bool), (v["name"], k)
            assert 0.0 <= v[k] <= 1.0, (v["name"], k)
        for k in ("score", "subscore"):
            assert v[k] == round(v[k], 6), (v["name"], k)


def assert_score_agrees(ours: float, felix: float, min_score: float, tol: float) -> None:
    """matching.score's contract against Felix's edist_score.

    Exact wherever Felix's score is at least min_score. Below it, Felix answers 0.0 or the true
    score depending on whether its banded edist gave up early; matching.score answers either
    Felix's value or 0.0, and in both cases stays below min_score (step 02 §2).
    """
    if felix >= min_score:
        assert math.isclose(ours, felix, abs_tol=tol)
    else:
        assert ours < min_score
        assert math.isclose(ours, felix, abs_tol=tol) or ours == 0.0


@pytest.mark.parametrize("v", VECTORS, ids=_ids(VECTORS))
def test_vector_reference(v):
    """The oracle reproduces Felix's output exactly, below min_score too."""
    na = ref.normalize(v["a"], **v["flags"])
    nb = ref.normalize(v["b"], **v["flags"])
    assert (na, nb) == (v["normalized_a"], v["normalized_b"])
    assert math.isclose(ref.score(na, nb, v["min_score"]), v["score"], abs_tol=TOLERANCE)
    assert math.isclose(ref.subscore(na, nb, v["min_score"]), v["subscore"], abs_tol=TOLERANCE)


@pytest.mark.parametrize("v", VECTORS, ids=_ids(VECTORS))
def test_vector_matching(v):
    na = matching.normalize(v["a"], **v["flags"])
    nb = matching.normalize(v["b"], **v["flags"])
    assert (na, nb) == (v["normalized_a"], v["normalized_b"])
    m = v["min_score"]
    assert_score_agrees(matching.score(na, nb, m), v["score"], m, TOLERANCE)
    assert math.isclose(matching.subscore(na, nb, m), v["subscore"], abs_tol=TOLERANCE)


# ---------------------------------------------------------------------------- properties

TEXT_CHARS = st.sampled_from(
    list("abcxyzABCXYZ 01")
    + list("ＡＢＺａｚ１")  # full-width
    + list("あいうがぱゝゟ")  # hiragana, including the iteration marks Felix folds too
    + list("アイウガパヽ")  # katakana
    + list("漢字分解")  # kanji
    + ["\U00020BB7"]  # one supplementary-plane character: two UTF-16 code units
)
TEXT = st.text(TEXT_CHARS, max_size=24)
MIN_SCORE = st.sampled_from(MIN_SCORES)

MARKUP_CHARS = st.sampled_from(
    list("abAB ｶﾞﾊﾟあア") + ["<b>", "</b>", "<BR>", "<br />", "<", ">", "&amp;", "&#x3042;", "&#12354;"]
    + ["&foo", "&", ";", "&lt;", "&#65", "\U00020BB7"]
)
MARKUP = st.lists(MARKUP_CHARS, max_size=12).map("".join)
FLAGS = st.fixed_dictionaries({"case": st.booleans(), "width": st.booleans(), "hira": st.booleans()})


@settings(max_examples=2000, deadline=None)
@given(a=TEXT, b=TEXT, m=MIN_SCORE)
def test_score_keeps_every_candidate_felix_keeps(a, b, m):
    felix = ref.score(a, b, m)
    ours = matching.score(a, b, m)
    if felix >= m:
        assert ours >= m
    assert_score_agrees(ours, felix, m, 1e-12)


@settings(max_examples=2000, deadline=None)
@given(entry=TEXT, query=TEXT, m=MIN_SCORE)
def test_subscore_keeps_every_candidate_felix_keeps(entry, query, m):
    felix = ref.subscore(entry, query, m)
    ours = matching.subscore(entry, query, m)
    if felix >= m:
        assert ours >= m
    assert math.isclose(ours, felix, abs_tol=1e-12)


@settings(max_examples=1000, deadline=None)
@given(text=MARKUP, flags=FLAGS)
def test_normalize_matches_reference(text, flags):
    assert matching.normalize(text, **flags) == ref.normalize(text, **flags)


@settings(max_examples=500, deadline=None)
@given(a=TEXT, b=TEXT)
def test_reference_edist_is_levenshtein_without_a_cutoff(a, b):
    # A check on the oracle: with min_score 0 Felix's banded edist is the plain distance.
    from rapidfuzz.distance import Levenshtein

    ua, ub = ref.to_units(a), ref.to_units(b)
    assert ref.Distance(0.0).edist(ua, ub) == Levenshtein.distance(ua, ub)


# ---------------------------------------------------------------------------- behaviours


def test_score_default_min_score_is_zero():
    assert matching.score("abcd", "abcx") == 0.75
    assert matching.score("abcd", "wxyz") == 0.0


def test_score_is_zero_once_the_distance_is_over_budget():
    # Felix's banded edist doesn't give up early here and answers the true score, 0.5, which
    # is below min_score. matching.score stops at the budget (rapidfuzz's cutoff) and says 0.0.
    assert ref.score("cdbabcba", "caccbcbcbb", 0.6) == 0.5
    assert matching.score("cdbabcba", "caccbcbcbb", 0.6) == 0.0
    assert matching.score("cdbabcba", "caccbcbcbb", 0.5) == 0.5


def test_score_counts_utf16_code_units():
    # U+20BB7 is two code units, so this is one edit in four units, not one in three.
    assert matching.score("\U00020BB7野家", "吉野家") == 0.5


def test_subscore_of_an_empty_entry_is_zero():
    assert matching.subscore("", "anything", 0.5) == 0.0


def test_subscore_is_one_for_a_substring():
    assert matching.subscore("cmyk分解", "this has cmyk分解 inside", 0.7) == 1.0


def test_normalize_keeps_an_out_of_range_numeric_entity():
    # Felix's strtoul overflows (ERANGE) and string2ulong throws, so Felix can't normalize
    # this at all. The server keeps the entity as written instead of failing.
    text = "x &#99999999999; y"
    assert matching.normalize(text, case=False, width=False, hira=False) == text
    assert ref.normalize(text, case=False, width=False, hira=False) == text


def test_entities_drop_combining_units_after_ampersand_and_semicolon():
    # wc_reader::advance() is CharNextW, which steps over combining marks and high surrogates
    # after the "&" or ";" it advances past. Values checked against Felix's compiled code.
    flags = {"case": False, "width": False, "hira": False}
    for module in (matching, ref):
        assert module.normalize("&#65;́̂z", **flags) == "Az"
        assert module.normalize("x&́amp;y", **flags) == "x&y"
        # the high surrogate of U+1F600 goes, leaving its low surrogate on its own
        assert module.normalize("&amp;\U0001F600", **flags) == "&\ude00"


def test_normalize_joins_a_split_surrogate_pair():
    # The same UTF-16 code units either way; normalize returns the canonical str.
    split = chr(0xD842) + chr(0xDFB7) + "d"
    assert matching.normalize(split, case=True, width=True, hira=True) == chr(0x20BB7) + "d"
    assert matching.normalize("𠮷d", case=True, width=True, hira=True) == "\U00020BB7d"


def test_normalize_stops_entity_conversion_at_nul():
    # convert_entities reads a C string, so everything after a NUL is dropped.
    flags = {"case": False, "width": False, "hira": False}
    assert matching.normalize("ab\0cd", **flags) == "ab"
    assert ref.normalize("ab\0cd", **flags) == "ab"


# ---------------------------------------------------------------------------- 2.x expectations
# legacy/MemoryServes/test/test_edist.py (TestGloss100), with 2.x's default normalization.

DEFAULTS_2X = {"case": True, "width": True, "hira": True}
RECORDS_2X = [("foo", "bar"), ("cmyk分解", "CMYK separation")]


def _gloss_hits(query, accept):
    hits = []
    for source, _trans in RECORDS_2X:
        source_cmp = matching.normalize(source, **DEFAULTS_2X)
        if accept(source_cmp, matching.normalize(query, **DEFAULTS_2X)):
            hits.append(source_cmp)
    return hits


def test_2x_gloss_simple():
    assert _gloss_hits("I luv foo!", lambda s, q: s in q) == ["foo"]
    assert _gloss_hits("I luv foo!", lambda s, q: matching.subscore(s, q, 1.0) == 1.0) == ["foo"]


def test_2x_gloss_mixed():
    query = "this has cmyk分解 inside"
    assert _gloss_hits(query, lambda s, q: s in q) == ["cmyk分解"]
    assert _gloss_hits(query, lambda s, q: matching.subscore(s, q, 1.0) == 1.0) == ["cmyk分解"]


def test_2x_gloss_mixed_70():
    hits = _gloss_hits("this has cmyk分解 inside", lambda s, q: matching.subscore(s, q, 0.7) >= 0.7)
    assert hits == ["cmyk分解"]


# ---------------------------------------------------------------------------- speed (informational)


def test_speed_smoke(record_property):
    """Not a gate (step 02 §5): one query against 100,000 40-unit entries at min_score 0.7."""
    import random

    rng = random.Random(2)
    words = ["memory", "serves", "felix", "translation", "record", "glossary", "the", "a", "of"]

    def sentence():
        return " ".join(rng.choice(words) for _ in range(8))[:40].ljust(40, ".")

    entries = [sentence() for _ in range(100_000)]
    query = sentence()
    start = time.perf_counter()
    hits = sum(1 for e in entries if matching.score(query, e, 0.7) >= 0.7)
    elapsed = time.perf_counter() - start
    record_property("seconds", round(elapsed, 3))
    print(f"\nspeed smoke: 100,000 entries in {elapsed:.3f} s, {hits} at or above 0.7")
