# Scoring vectors

`vectors.json` holds golden cases for `memoryserves.matching` (contract C3 of the Memory Serves
rescue plan). Each entry is:

```
{"name", "a", "b", "flags": {"case", "width", "hira"},
 "normalized_a", "normalized_b", "min_score", "score", "subscore"}
```

- `normalized_a` / `normalized_b`: Felix's `CmpMaker(width, hira, case).make_cmp()` of `a` / `b`.
- `score`: Felix's `Distance(min_score).edist_score(normalized_a, normalized_b)`.
- `subscore`: the same `Distance` object's `subdist_score(normalized_a, normalized_b)`, with
  `a` as the glossary entry and `b` as the query.
- Scores are rounded to 6 decimals; compare with an absolute tolerance of 1e-6.

## How they were produced

The expected values are **Felix's own output**, not hand-derived. `tools/felix_reference/`
compiles Felix's unmodified sources (`Felix/segment.h`, `common/tag_stripper.h`,
`common/stringex.h`, `common/distance.cpp`) with MSVC (x86, release flags) and Boost 1.91 into
a small harness, `felixref.exe`, and runs the inputs in `tools/felix_reference/vector_cases.py`
through it:

```
tools\felix_reference\build.bat <felix-cat checkout>
.venv\Scripts\python tools\felix_reference\felixref.py vectors
```

`build.bat` needs Visual Studio with the x86 C++ tools (found with `vswhere`, or set
`VSINSTALL`) and Boost: headers at `BOOST_DIR` (default `C:\local\boost_1_91_0`) and 32-bit
libraries at `BOOST_LIBDIR` (default `%BOOST_DIR%\lib32-msvc-14.5`; Boost.JSON auto-links
Boost.Container). The executable goes to `tools\felix_reference\build\` (git-ignored).

The felix-cat sources were those of branch `feature/memory-serves-client` at `e44d082`.

The same harness generated `src/memoryserves/_felix_tables.py` (`felixref.py tables`) and is
what `felixref.py crosscheck` compares `memoryserves.matching` and `tests/felix_reference.py`
against on random input. None of this runs in CI; the committed files are what the tests use.

## What the server suite checks

`tests/test_matching.py` checks every vector against `tests/felix_reference.py` exactly, and
against `memoryserves.matching` exactly for `normalized_*` and `subscore`. For `score`,
`matching` is exact wherever Felix's score is at least `min_score`; below it, `matching` gives
Felix's value or 0.0 (Felix's own answer there depends on whether its banded `edist` gave up
early, and the server has no use for it).

## Felix

felix-cat vendors this file as `TestData/memory_serves/v1/scoring/vectors.json`, pinned by the
server tag in `TestData/memory_serves/v1/PINNED_VERSION.txt` (contract C6), and checks it
against the C++ code in its own test suite.
