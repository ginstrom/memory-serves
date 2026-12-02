"""Inputs for fixtures/scoring/vectors.json. ``felixref.py vectors`` adds Felix's outputs.

Each case: name, a, b, flags, min_score. ``a`` is the record (or glossary entry), ``b`` the
query; the expected values are Felix's ``make_cmp`` of each and its ``edist_score(a, b)`` and
``subdist_score(a, b)`` under ``Distance(min_score)``.
"""


def _flags(case=False, width=False, hira=False):
    return {"case": case, "width": width, "hira": hira}


NONE = _flags()
ALL = _flags(True, True, True)
CASE = _flags(case=True)
WIDTH = _flags(width=True)
HIRA = _flags(hira=True)


def _case(name, a, b, flags=NONE, min_score=0.0):
    return {"name": name, "a": a, "b": b, "flags": flags, "min_score": min_score}


def _length_filter(min_score, maxdiff):
    """b is 10 units; a is shorter by exactly maxdiff (inside) and by maxdiff + 1 (outside)."""
    b = "a" * 10
    return [
        _case(f"length-filter-{min_score}-inside", "a" * (10 - maxdiff), b, NONE, min_score),
        _case(f"length-filter-{min_score}-outside", "a" * (9 - maxdiff), b, NONE, min_score),
    ]


SENTENCE = "The quick brown fox jumps over the lazy dog"  # 43 units

CASES = [
    # empty and identical
    _case("empty-both", "", ""),
    _case("empty-a", "", "abc", NONE, 0.5),
    _case("empty-b", "abc", "", NONE, 0.5),
    _case("identical-ascii", "hello world", "hello world", NONE, 0.7),
    _case("identical-japanese", "日本語のテキスト", "日本語のテキスト", NONE, 1.0),
    _case("identical-min-1.0-one-off", "abcdefghij", "abcdefghiX", NONE, 1.0),
    # one-unit edits
    _case("edit-substitute-start", "cat sat", "bat sat", NONE, 0.5),
    _case("edit-substitute-middle", "abcdefghij", "abcdXfghij", NONE, 0.7),
    _case("edit-substitute-end", "abcdefghij", "abcdefghiX", NONE, 0.7),
    _case("edit-insert-middle", "abcdefghi", "abcdeXfghi", NONE, 0.8),
    _case("edit-delete-start", "abcdefghij", "bcdefghij", NONE, 0.8),
    _case("edit-transpose", "abcd", "abdc", NONE, 0.5),
    _case("edit-single-char-a", "x", "abxcd", NONE, 0.0),
    _case("edit-single-char-a-absent", "y", "abxcd", NONE, 0.0),
    _case("sentence-three-edits-0.9", SENTENCE, "The quick brown cat jumps over the lazy dogs", NONE, 0.9),
    _case("sentence-three-edits-0.8", SENTENCE, "The quick brown cat jumps over the lazy dogs", NONE, 0.8),
    _case("sentence-unrelated-0.5", SENTENCE, "Lorem ipsum dolor sit amet, consectetur", NONE, 0.5),
    # the length prefilter: maxdiff = b_len - (size_t)(b_len * min_score)
    *_length_filter(0.5, 5),
    *_length_filter(0.7, 3),  # 10 * 0.7 is exactly 7.0 in double arithmetic
    *_length_filter(0.8, 2),
    *_length_filter(1.0, 0),
    _case("length-filter-0.57-double-truncation", "a" * 56, "a" * 100, NONE, 0.57),
    _case("length-filter-0.57-outside", "a" * 55, "a" * 100, NONE, 0.57),
    # the maxalike (multiset intersection) prefilter
    _case("maxalike-rejects", "abcdefghij", "klmnopqrst", NONE, 0.5),
    _case("maxalike-rejects-partial", "abcdefghij", "abcdeklmno", NONE, 0.7),
    _case("maxalike-passes-anagram-0.7", "abcdefghij", "jihgfedcba", NONE, 0.7),
    _case("maxalike-passes-anagram-0.0", "abcdefghij", "jihgfedcba", NONE, 0.0),
    # edist's early exit: below min_score, Felix answers 0.0 when a row of its banded table
    # is over budget, and the true score otherwise.
    _case("early-exit-taken", "caacab", "cadacd", NONE, 0.7),  # true score 0.5
    _case("early-exit-not-taken-below-min", "cdbabcba", "caccbcbcbb", NONE, 0.6),
    _case("below-min-single-unit-after-trim", "ab", "bba", NONE, 0.8),
    # hiragana / katakana
    _case("hira-off", "ひらがなテキスト", "ヒラガナテキスト", NONE, 0.5),
    _case("hira-on", "ひらがなテキスト", "ヒラガナテキスト", HIRA, 0.5),
    _case("hira-on-mixed-long-vowel", "ぴーす", "ピース", HIRA, 0.7),
    _case("hira-on-iteration-marks", "ゝゞゟ", "ヽヾヿ", HIRA, 1.0),
    _case("hira-katakana-unchanged", "カタカナ", "カタカナ", HIRA, 1.0),
    # width
    _case("width-off", "ＡＢＣ１２３", "ABC123", NONE, 0.5),
    _case("width-on", "ＡＢＣ１２３", "ABC123", WIDTH, 0.5),
    _case("width-z-quirk", "ＸＹＺ", "XYZ", WIDTH, 0.5),
    _case("width-z-lower-quirk", "ｘｙｚ", "xyz", WIDTH, 0.5),
    _case("width-z-with-case", "ＸＹＺ", "xyz", _flags(case=True, width=True), 0.5),
    _case("width-punctuation", "１，０００．５！（ｙｅｓ）", "1,000.5!(yes)", WIDTH, 0.8),
    _case("width-halfwidth-kana-voiced", "ｶﾞｷﾞｸﾞ", "ガギグ", WIDTH, 0.8),
    _case("width-halfwidth-kana-semi-voiced", "ﾊﾟﾋﾟﾌﾞ", "パピブ", WIDTH, 0.8),
    _case("width-halfwidth-vu-not-combined", "ｳﾞｧ", "ヴァ", WIDTH, 0.5),
    _case("width-halfwidth-kana-plain", "ｱｲｳｴｵ", "アイウエオ", WIDTH, 1.0),
    # case
    _case("case-off", "Hello WORLD", "hello world", NONE, 0.5),
    _case("case-on", "Hello WORLD", "hello world", CASE, 0.5),
    _case("case-latin1-unchanged", "ÄÖÜ Straße", "äöü straße", CASE, 0.5),
    _case("case-latin-extended", "ĀĒĪŌŪ", "āēīōū", CASE, 1.0),
    _case("case-greek", "ΑΒΓΔ", "αβγδ", CASE, 1.0),
    _case("case-cyrillic", "ДОМ", "дом", CASE, 1.0),
    _case("case-fullwidth-only", "ＡＢＣ", "ａｂｃ", CASE, 1.0),
    # tags
    _case("tags-bold", "<b>bold</b> text", "bold text", NONE, 0.9),
    _case("tags-BR", "line<BR>break", "line\nbreak", NONE, 1.0),
    _case("tags-br-slash", "line<br />break", "line\nbreak", NONE, 1.0),
    _case("tags-font", '<font color="red">red</font> alert', "red alert", NONE, 1.0),
    _case("tags-not-a-tag", "a < b and c > d", "a  d", NONE, 0.0),
    _case("tags-japanese-name", "x<あ>y", "xy", NONE, 1.0),
    _case("tags-double-open", "x<<y>z", "x<z", NONE, 1.0),
    # entities
    _case("entity-amp", "Tom &amp; Jerry", "Tom & Jerry", NONE, 1.0),
    _case("entity-lt-gt-survive-tag-strip", "&lt;b&gt;x&lt;/b&gt;", "<b>x</b>", NONE, 1.0),
    _case("entity-hex", "&#x3042;いう", "あいう", NONE, 1.0),
    _case("entity-decimal", "&#12354;いう", "あいう", NONE, 1.0),
    _case("entity-unknown", "&foo; bar", "&foo; bar", NONE, 1.0),
    _case("entity-no-semicolon", "a &amp b", "a & b", NONE, 1.0),
    _case("entity-bare-ampersand", "AT&T", "AT&T", NONE, 1.0),
    _case("entity-nbsp-cent", "5&nbsp;&cent;", "5 ¢", NONE, 1.0),
    _case("entity-surrogate-pair", "&#xD842;&#xDFB7;野家", "𠮷野家", NONE, 1.0),
    _case("entity-hex-0x-prefix", "&#x0x41;BC", "ABC", NONE, 1.0),
    # wc_reader::advance is CharNextW, which also steps over combining marks after "&" or ";"
    _case("entity-drops-combining-mark-after-semicolon", "e&amp;́x", "e&x", NONE, 1.0),
    _case("entity-drops-combining-mark-after-ampersand", "&́amp;x", "&x", NONE, 1.0),
    # supplementary plane: two UTF-16 code units each
    _case("astral-vs-bmp", "𠮷野家", "吉野家", NONE, 0.5),
    _case("astral-identical", "𠮷野家", "𠮷野家", NONE, 1.0),
    _case("astral-emoji-edit", "ok 😀 good", "ok 😁 good", NONE, 0.8),
    # glossary style: a is a term, b a sentence
    _case("gloss-simple-2x", "foo", "I luv foo!", NONE, 1.0),
    _case("gloss-mixed-2x", "cmyk分解", "this has cmyk分解 inside", NONE, 1.0),
    _case("gloss-mixed-70-2x", "cmyk分解", "this has cmyk分解 inside", NONE, 0.7),
    _case("gloss-near", "cmyk分界", "this has cmyk分解 inside", NONE, 0.7),
    _case("gloss-absent", "xyz", "abc def", NONE, 0.5),
    _case("gloss-entry-longer", "abcdef", "abc", NONE, 0.5),
    _case("gloss-astral-term", "𠮷", "the 𠮷 shop", NONE, 1.0),
    # everything at once
    _case("all-flags", "<b>ＴＥＳＴ</b> ひらがな", "test ヒラガナ", ALL, 0.8),
    _case("all-flags-halfwidth", "ﾃｽﾄ ＤＡＴＡ", "てすと data", ALL, 0.8),
]
