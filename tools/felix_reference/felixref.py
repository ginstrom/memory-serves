"""Drive Felix's own matching code (built by build.bat) to produce reference data.

Subcommands (run from the repo root with the repo's Python):

    python tools/felix_reference/felixref.py tables <felix-cat checkout>
        Probes every UTF-16 code unit through Felix and writes src/memoryserves/_felix_tables.py.
    python tools/felix_reference/felixref.py vectors
        Runs tools/felix_reference/vector_cases.py through Felix and writes
        fixtures/scoring/vectors.json.
    python tools/felix_reference/felixref.py crosscheck [--count N] [--seed S]
        Runs random cases through Felix, tests/felix_reference.py and memoryserves.matching
        and reports every disagreement. Exits 1 if there is one.

The harness is tools/felix_reference/build/felixref.exe (build it with build.bat first).
Nothing here runs in CI; the committed outputs are what the tests use.
"""

import argparse
import json
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
EXE = HERE / "build" / "felixref.exe"
TABLES = ROOT / "src" / "memoryserves" / "_felix_tables.py"
VECTORS = ROOT / "fixtures" / "scoring" / "vectors.json"

sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(HERE)]


def units(s: str) -> list[int]:
    b = s.encode("utf-16-le", "surrogatepass")
    return [int.from_bytes(b[i : i + 2], "little") for i in range(0, len(b), 2)]


def from_units(us: list[int]) -> str:
    return b"".join(u.to_bytes(2, "little") for u in us).decode("utf-16-le", "surrogatepass")


def run_felix(cases: list[dict]) -> list[dict]:
    """cases: dicts with str a, b, bool case/width/hira, float min_score."""
    payload = [
        {
            "a": units(c["a"]),
            "b": units(c["b"]),
            "case": c["case"],
            "width": c["width"],
            "hira": c["hira"],
            "min_score": c["min_score"],
        }
        for c in cases
    ]
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.json"
        dst = Path(tmp) / "out.json"
        src.write_text(json.dumps(payload), encoding="ascii")
        subprocess.run([str(EXE), str(src), str(dst)], check=True)
        out = json.loads(dst.read_text(encoding="ascii"))
    # json.loads turns \uXXXX escapes back into code points; rejoin surrogate pairs.
    for o in out:
        for k in ("na", "nb"):
            o[k] = o[k].encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")
    return out


def _flags(case=False, width=False, hira=False):
    return {"case": case, "width": width, "hira": hira, "min_score": 0.0}


# ---------------------------------------------------------------------------- tables


def make_tables(felix_root: Path) -> None:
    all_units = range(1, 0x10000)
    probes: list[tuple[str, int, dict]] = []
    for u in all_units:
        c = chr(u)
        probes.append(("case", u, {"a": c, "b": "", **_flags(case=True)}))
        probes.append(("width", u, {"a": c, "b": "", **_flags(width=True)}))
        probes.append(("hira", u, {"a": c, "b": "", **_flags(hira=True)}))
        probes.append(("word", u, {"a": "x<" + c + "y>z", "b": "", **_flags()}))
        if c not in "&;<> ":
            probes.append(("skip", u, {"a": "&amp;" + c + c + "z", "b": "", **_flags()}))
    for u in range(0xFF61, 0xFFA0):
        for mark in (0xFF9E, 0xFF9F):
            probes.append(("voiced", (u, mark), {"a": chr(u) + chr(mark), "b": "", **_flags(width=True)}))
    header = (felix_root / "common" / "tag_stripper.h").read_text(encoding="utf-8", errors="replace")
    names = sorted(set(re.findall(r'm_symbols\[L"(\w+)"\]', header)))
    for name in names:
        probes.append(("entity", name, {"a": "&" + name + ";", "b": "", **_flags()}))

    results = run_felix([p[2] for p in probes])
    lower, width, voiced, word, skip, entities, hira = {}, {}, {}, [], [], {}, {}
    for (kind, key, case), res in zip(probes, results, strict=True):
        assert not res["error"], (kind, key, res)
        na = units(res["na"])
        if kind == "case" and na != [key]:
            assert len(na) == 1
            lower[key] = na[0]
        elif kind == "width" and na != [key]:
            assert len(na) == 1
            width[key] = na[0]
        elif kind == "hira" and na != [key]:
            assert len(na) == 1
            hira[key] = na[0]
        elif kind == "voiced" and len(na) == 1:
            voiced[key] = na[0]
        elif kind == "word" and res["na"] == "xz":
            word.append(key)
        elif kind == "skip" and na != units("&" + chr(key) * 2 + "z"):
            assert na == units("&z"), (key, na)  # both copies skipped, or neither
            skip.append(key)
        elif kind == "entity":
            assert len(na) == 1, (key, na)
            entities[key] = na[0]

    # Hiragana folding is a fixed offset (stringex.h); the probe only confirms it.
    assert hira == {u: u + 0x60 for u in range(0x3041, 0x30A0)}, "hiragana range changed"

    def to_ranges(us):
        rs = []
        for u in us:
            if rs and rs[-1][1] == u - 1:
                rs[-1][1] = u
            else:
                rs.append([u, u])
        return "\n".join(
            "    " + ", ".join(f"(0x{lo:04X}, 0x{hi:04X})" for lo, hi in rs[i : i + 5]) + ","
            for i in range(0, len(rs), 5)
        )

    def hexmap(d, per_line=6):
        items = [f"0x{k:04X}: 0x{v:04X}" for k, v in sorted(d.items())]
        lines = [", ".join(items[i : i + per_line]) + "," for i in range(0, len(items), per_line)]
        return "\n".join("    " + line for line in lines)

    voiced_items = ",\n".join(
        f"    (0x{b:04X}, 0x{m:04X}): 0x{v:04X}" for (b, m), v in sorted(voiced.items())
    )
    ents = "\n".join(f'    "{k}": "\\u{v:04x}",' for k, v in sorted(entities.items()))
    TABLES.write_text(
        f'''"""Tables of Felix's normalization behaviour, generated by running Felix's own code.

Generated by ``tools/felix_reference/felixref.py tables``: every UTF-16 code unit was passed
through Felix's ``CmpMaker::make_cmp`` (``Felix/segment.h``) compiled with MSVC (x86, ``/MD``,
the release flags) by ``tools/felix_reference/build.bat``. Do not edit by hand; regenerate.
"""

# boost::to_lower under Felix's global locale (the classic "C" locale; Felix never sets one).
# MSVC's C-locale towlower: ASCII, Latin Extended, Greek, Cyrillic, full-width A-Z and more,
# but not Latin-1 (U+00C0-U+00DE stay upper case).
LOWER = {{
{hexmap(lower)}
}}

# str::normalize_width (common/stringex.h), one code unit at a time.
WIDTH = {{
{hexmap(width)}
}}

# str::normalize_width: a half-width kana followed by a voicing mark becomes one code unit.
WIDTH_VOICED = {{
{voiced_items},
}}

# Code units that may follow "<" to open a tag: strip_tags_only's [!\\w/] as Felix's
# boost::wregex matches it (MSVC's wide-character classes, not Python's \\w).
TAG_START_RANGES = (
{to_ranges(word)}
)

# Code units that wc_reader::advance() also steps over after the character it advances
# past: CharNextW (Windows) counts them as part of that character (combining marks, high
# surrogates). convert_entities advances past "&" and past an entity's ";", so these are
# dropped there. Measured on Windows 11 (10.0.22621); CharNextW uses the OS's tables.
CHARNEXT_SKIP_RANGES = (
{to_ranges(skip)}
)

# The named entities in tag_stripper.h's symbol_map, as Felix converts "&name;".
ENTITIES = {{
{ents}
}}
''',
        encoding="utf-8",
        newline="\n",
    )
    print(
        f"wrote {TABLES.relative_to(ROOT)}: {len(lower)} lower, {len(width)} width, "
        f"{len(voiced)} voiced, {len(word)} tag-start units, "
        f"{len(skip)} CharNextW-skipped units, {len(entities)} entities"
    )


# ---------------------------------------------------------------------------- vectors


def make_vectors() -> None:
    from vector_cases import CASES

    names = [c["name"] for c in CASES]
    assert len(names) == len(set(names)), "duplicate vector names"
    results = run_felix(
        [{"a": c["a"], "b": c["b"], **c["flags"], "min_score": c["min_score"]} for c in CASES]
    )
    vectors = []
    for c, res in zip(CASES, results, strict=True):
        assert not res["error"], (c["name"], res)
        vectors.append(
            {
                "name": c["name"],
                "a": c["a"],
                "b": c["b"],
                "flags": c["flags"],
                "normalized_a": res["na"],
                "normalized_b": res["nb"],
                "min_score": c["min_score"],
                "score": round(res["score"], 6),
                "subscore": round(res["subscore"], 6),
            }
        )
    VECTORS.write_text(
        json.dumps(vectors, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {VECTORS.relative_to(ROOT)}: {len(vectors)} vectors")


# ---------------------------------------------------------------------------- crosscheck

TOKENS = (
    list("abcdeABCDE xyz012")
    + list("ＡＢＣＺａｚ１２，．！")
    + list("ｶｷﾊﾋｳｱﾞﾟｰ")
    + list("あいうがぱゝゞゟアイウガパ")
    + list("漢字分解")
    + list("ÄÖäöΑΩαωДд")
    + ["\U00020BB7", "\U0001F600", "\ud842", "\udfb7", "\x00"]
    + ["<b>", "</b>", "<BR>", "<br />", "<br/>", '<font color="red">', "<", ">", "<あ>", "< b>"]
    + ["&amp;", "&lt;", "&gt", "&nbsp;", "&cent;", "&#x3042;", "&#12354;", "&#X41;", "&foo;"]
    + ["&", "&;", "& ", "&#65", "&#x0x41;", "&# 65;", "&#-65;", "&#xD842;&#xDFB7;", "&#0;"]
)


def random_text(rng: random.Random) -> str:
    return "".join(rng.choice(TOKENS) for _ in range(rng.choice((0, 1, 2, 3, 5, 8, 12, 20, 30))))


def mutate(rng: random.Random, s: str) -> str:
    chars = list(s)
    for _ in range(rng.randint(0, 4)):
        op = rng.randint(0, 2)
        pos = rng.randint(0, len(chars))
        if op == 0:
            chars.insert(pos, rng.choice(TOKENS))
        elif chars and pos < len(chars):
            if op == 1:
                del chars[pos]
            else:
                chars[pos] = rng.choice(TOKENS)
    return "".join(chars)


def crosscheck(count: int, seed: int) -> int:
    from memoryserves import matching
    from tests import felix_reference as ref

    rng = random.Random(seed)
    cases = []
    for _ in range(count):
        a = random_text(rng)
        b = mutate(rng, a) if rng.random() < 0.6 else random_text(rng)
        if rng.random() < 0.3:
            a, b = b, a
        if rng.random() < 0.2:  # glossary style: a term inside a sentence
            b = random_text(rng) + mutate(rng, a) + random_text(rng)
        cases.append(
            {
                "a": a,
                "b": b,
                "case": rng.random() < 0.5,
                "width": rng.random() < 0.5,
                "hira": rng.random() < 0.5,
                "min_score": rng.choice((0.0, 0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1.0)),
            }
        )
    results = run_felix(cases)
    bad = 0
    errors = 0
    below_min_zero = [0]
    for c, res in zip(cases, results, strict=True):
        if res["error"]:
            errors += 1
            continue
        flags = {k: c[k] for k in ("case", "width", "hira")}
        m = c["min_score"]
        got = {}
        for label, mod in (("reference", ref), ("matching", matching)):
            na = mod.normalize(c["a"], **flags)
            nb = mod.normalize(c["b"], **flags)
            got[label] = (na, nb, mod.score(na, nb, m), mod.subscore(na, nb, m))
        want = (res["na"], res["nb"], res["score"], res["subscore"])
        for label, g in got.items():
            same = g[:2] == want[:2] and abs(g[3] - want[3]) <= 1e-9
            score_same = abs(g[2] - want[2]) <= 1e-9
            if label == "matching" and not score_same and want[2] < m:
                # matching.score's contract below min_score: Felix's value or 0.0.
                score_same = g[2] == 0.0
                below_min_zero[0] += score_same
            if not (same and score_same):
                bad += 1
                print(f"MISMATCH {label}: {c!r}\n  felix={want!r}\n  {label}={g!r}")
    print(
        f"crosscheck: {count} cases, {errors} where Felix threw (skipped), {bad} mismatches; "
        f"matching.score gave 0.0 for Felix's below-min_score value in {below_min_zero[0]}"
    )
    return 1 if bad else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tables")
    t.add_argument("felix_root", type=Path)
    sub.add_parser("vectors")
    x = sub.add_parser("crosscheck")
    x.add_argument("--count", type=int, default=20000)
    x.add_argument("--seed", type=int, default=2026)
    args = p.parse_args(argv)
    if args.cmd == "tables":
        make_tables(args.felix_root)
    elif args.cmd == "vectors":
        make_vectors()
    else:
        return crosscheck(args.count, args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
