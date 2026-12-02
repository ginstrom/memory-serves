"""Search filters and search-and-replace, ported from 2.1.3's ``search.py`` and ``globalsearch.py``.

The pure helpers keep their 2.x behaviour, on ``model.Record`` objects. Records no longer carry
``source_cmp``/``trans_cmp``: the filters normalize with the function they are given, which
defaults to the default preferences (all normalization on); the store-backed functions use the
store's current settings.

The store-backed functions (``search_records``, ``replace_find``, ``replace_record``,
``replace_all``) are the data side of the 2.x memory and global search/replace pages. A
``memory_id`` of ``None`` means every memory (the 2.x global search). The web handlers that call
them are step 05's.
"""

import dataclasses
import os
import re
import urllib.parse
from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import UTC, datetime
from typing import Any, NamedTuple

from memoryserves import settings
from memoryserves.matching import _strip_tags as strip
from memoryserves.model import Record, make_key_both, make_key_source, utc_now
from memoryserves.store import KeyConflict, Store

# strip: 2.x normalizer.strip, which removes tags only.
PAGE_SIZE = 20  # The number of records per page
PAGE_RANGE = 10  # The range of pages to display in navigation

Normalizer = Callable[[str], str]


def make_xml_filename(name: str, is_memory: bool) -> str:
    """Make sure the download filename has an .ftm (memory) or .fgloss (glossary) extension."""
    ext = "ftm" if is_memory else "fgloss"
    name = name.strip().replace(" ", "_")
    if name.lower().endswith("."):
        return name + ext
    base = os.path.splitext(name)[0]
    return base + "." + ext


def make_tmx_filename(name: str) -> str:
    """Make sure the download filename has a .tmx extension."""
    name = name.strip().replace(" ", "_")
    if name.lower().endswith("."):
        return name + "tmx"
    base = os.path.splitext(name)[0]
    return base + ".tmx"


def mem_truther(value) -> str:
    """Convert a truth value into "true" or "false"; anything not a form of true is "false"."""
    return {True: "true", "True": "true", "true": "true"}.get(value, "false")


def slice_recs(records: Sequence, context: dict) -> list:
    """The page of ``records`` that ``context`` (from ``set_pagination``) selects."""
    return list(records[context["page_start"] : context["page_end"]])


def get_page_range(current: int, total: int) -> list[int]:
    """The page numbers to show around ``current``, out of ``total`` pages.

    >>> get_page_range(50, 100)
    [45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55]
    >>> get_page_range(1, 100)
    [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    >>> get_page_range(99, 100)
    [90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100]
    >>> get_page_range(5, 6)
    [1, 2, 3, 4, 5, 6]
    """
    if total < PAGE_RANGE:
        return list(range(1, total + 1))
    half_range = PAGE_RANGE // 2
    start = max(1, current - half_range)
    end = min(total + 1, current + half_range + 1)
    if start == 1:
        end = min(PAGE_RANGE + 1, total + 1)
    if end == total + 1:
        start = max(1, total - PAGE_RANGE)
    return list(range(start, end))


def format_num(num: int) -> str:
    """A count with thousands separators (2.x ``presentation.format_num``)."""
    return f"{int(num):,}"


def set_pagination(context: dict, page, count: int) -> dict:
    """Set the pagination information for search and browse pages."""
    page = int(page)
    start = max(0, page - 1) * PAGE_SIZE
    end = start + PAGE_SIZE
    context["num"] = format_num(count)
    context["page"] = page
    context["has_next"] = count > end
    context["next_page"] = page + 1
    context["has_prev"] = page > 1
    context["prev_page"] = page - 1
    context["page_size"] = PAGE_SIZE
    context["page_start"] = start
    context["page_end"] = end
    num_pages = count // PAGE_SIZE + min(1, count % PAGE_SIZE)
    context["last_page"] = num_pages
    context["pages"] = get_page_range(page, num_pages)
    context["num_pages"] = format_num(num_pages)
    return context


def smooth_queryfilters(queryfilters) -> list[str]:
    """A single query filter string becomes a one-item list."""
    if isinstance(queryfilters, str):
        return [queryfilters]
    return list(queryfilters)


def exclude(qf: str, queryfilters: Iterable[str]) -> list[str]:
    """The query filters without ``qf``."""
    return [t for t in queryfilters if t != qf]


def make_querylink(terms: Iterable[str]) -> str:
    """The query string (``?queryfilters=...&amp;...``) for the given filters."""
    link = "&amp;".join(f"queryfilters={urllib.parse.quote_plus(term)}" for term in terms)
    return "?" + link if link else ""


def get_queryfilters(search_query: str, queryfilters) -> list[str]:
    """The query filters, plus ``search_query`` if it isn't empty."""
    queryfilters = smooth_queryfilters(queryfilters or [])
    if search_query:
        queryfilters.append(search_query)
    return queryfilters


_TAGS = (
    "source", "trans", "context",
    "created-by", "created-before", "created-after",
    "modified-by", "modified-before", "modified-after",
    # reliability-gt etc. before reliability, as 2.x tested them
    "reliability-gt", "reliability-gte", "reliability-lt", "reliability-lte", "reliability",
    "validated",
    "refcount", "refcount-gt", "refcount-gte", "refcount-lt", "refcount-lte",
)


class SearchQuery:
    """A search term: an optional ``tag:``, an optional ``regex:``, and the query."""

    def __init__(self, query: str):
        self.querytype = "general"
        self.isregex = False
        self.query = query
        self.parse_query(query)

    def parse_query(self, term: str) -> None:
        if term.startswith("regex:"):
            self.isregex = True
            term = term[len("regex:") :]
        for tag in _TAGS:
            if term.startswith(tag + ":"):
                self.querytype = tag
                self.query = term[len(tag) + 1 :]
                break
        else:
            self.querytype = "general"
            self.query = term
        if self.query.startswith("regex:"):
            self.isregex = True
            self.query = self.query[len("regex:") :]

    def __str__(self):  # pragma: no cover
        return f"[{self.querytype}] [{self.isregex}] {self.query}"


def term_to_date(term: str) -> datetime:
    """``YYYY-MM-DD`` (or ``/`` or ``:`` separated) as midnight UTC."""
    year, month, day = re.split("[:/-]", term)
    return datetime(int(year), int(month), int(day), tzinfo=UTC)


def refine_replacefrom(records: Iterable[Record], term: str, normalize: Normalizer = settings.DEFAULT_NORMALIZER):
    """Narrow ``records`` for a replace; the value-setting forms (``created:`` etc.) match all."""
    for dontcare in ("created:", "reliability:", "validated:", "refcount:", "modified:"):
        if term.startswith(dontcare):
            return records
    return refine_query(records, term, normalize)


def _text_filter(sq: SearchQuery, field: str, normalize: Normalizer, records):
    if sq.isregex:
        return (r for r in records if re.search(sq.query, strip(getattr(r, field))))
    search_query = normalize(sq.query)
    if search_query.strip() == "*":
        return records
    return (r for r in records if search_query in normalize(getattr(r, field)))


def _person_filter(sq: SearchQuery, field: str, records):
    if sq.isregex:
        return (r for r in records if re.search(sq.query, getattr(r, field)))
    search_query = sq.query.lower()
    if search_query.strip() == "*":
        return records
    return (r for r in records if search_query in getattr(r, field).lower())


def _before(field: str, when: datetime) -> Callable[[Record], bool]:
    return lambda r: getattr(r, field) is not None and getattr(r, field) < when


def _after(field: str, when: datetime) -> Callable[[Record], bool]:
    return lambda r: getattr(r, field) is not None and getattr(r, field) > when


_COMPARE: dict[str, Callable[[int, int], bool]] = {
    "": lambda a, b: a == b,
    "-gt": lambda a, b: a > b,
    "-gte": lambda a, b: a >= b,
    "-lt": lambda a, b: a < b,
    "-lte": lambda a, b: a <= b,
}


def refine_query(records: Iterable[Record], term: str, normalize: Normalizer = settings.DEFAULT_NORMALIZER):
    """Narrow ``records`` to those that match the search term (lazily, keeping their order)."""
    sq = SearchQuery(term)
    kind = sq.querytype

    if kind in ("source", "trans", "context"):
        return _text_filter(sq, kind, normalize, records)
    if kind in ("created-by", "modified-by"):
        return _person_filter(sq, kind.replace("-", "_"), records)
    if kind == "created-before":
        return filter(_before("date_created", term_to_date(sq.query)), records)
    if kind == "created-after":
        return filter(_after("date_created", term_to_date(sq.query)), records)
    if kind == "modified-before":
        return filter(_before("last_modified", term_to_date(sq.query)), records)
    if kind == "modified-after":
        return filter(_after("last_modified", term_to_date(sq.query)), records)
    if kind.startswith("reliability"):
        value, compare = int(sq.query), _COMPARE[kind[len("reliability") :]]
        return (r for r in records if compare(r.reliability, value))
    if kind.startswith("refcount"):
        value, compare = int(sq.query), _COMPARE[kind[len("refcount") :]]
        return (r for r in records if compare(r.ref_count, value))
    if kind == "validated":
        validated = {"true": True, "false": False}.get(sq.query.lower(), False)
        return (r for r in records if r.validated == validated)

    # general
    if sq.isregex:
        return (r for r in records if re.search(sq.query, strip(r.source)) or re.search(sq.query, strip(r.trans)))
    search_query = normalize(sq.query)
    if search_query == "*":
        return records
    return (r for r in records if search_query in normalize(r.source) or search_query in normalize(r.trans))


def do_replacement(context: dict[str, Any]) -> Record:
    """The record ``context["found"]`` with ``replacefrom`` replaced by ``replaceto``.

    The found record is not changed; the result is a copy with the same id.
    """
    found: Record = context["found"]
    replacefrom: str = context["replacefrom"]
    replaceto: str = context["replaceto"]
    fromquery = SearchQuery(replacefrom)
    toquery = SearchQuery(replaceto)
    kind = fromquery.querytype

    def replaced(field: str, search_query: str) -> Record:
        current = getattr(found, field)
        if fromquery.isregex:
            changed = re.sub(fromquery.query, toquery.query, current)
        elif search_query == "*":
            changed = replaceto
        else:
            changed = current.replace(search_query, replaceto)
        return dataclasses.replace(found, **{field: changed})

    if kind in ("source", "trans"):
        return replaced(kind, fromquery.query)
    if kind in ("context", "created-by", "modified-by"):
        field = kind.replace("-", "_")
        return replaced(field, replacefrom[len(field) + 1 :])

    if replacefrom.startswith("created:"):
        return dataclasses.replace(found, date_created=term_to_date(replaceto))
    if replacefrom.startswith("modified:"):
        return dataclasses.replace(found, last_modified=term_to_date(replaceto))
    if replacefrom.startswith("reliability:"):
        return dataclasses.replace(found, reliability=int(replaceto))
    if replacefrom.startswith("validated:"):
        return dataclasses.replace(found, validated={"true": True, "false": False}.get(replaceto, False))
    if replacefrom.startswith("refcount:"):
        return dataclasses.replace(found, ref_count=int(replaceto))

    # general: source and trans
    if fromquery.isregex:
        return dataclasses.replace(
            found,
            source=re.sub(fromquery.query, toquery.query, found.source),
            trans=re.sub(fromquery.query, toquery.query, found.trans),
        )
    return dataclasses.replace(
        found,
        source=found.source.replace(replacefrom, replaceto),
        trans=found.trans.replace(replacefrom, replaceto),
    )


# ---------------------------------------------------------------------------- store-backed


def store_normalizer(store: Store) -> Normalizer:
    """The normalizer for the store's current ``normalize_*`` settings."""
    return settings.make_normalizer({key: store.get_setting(key) for key in settings.NORMALIZE_KEYS})


def _all_records(store: Store, memory_id: int | None) -> list[Record]:
    return store.find_records(memory_id, lambda record: True, None)


def filter_records(records: Iterable[Record], queryfilters: Iterable[str], normalize: Normalizer) -> Iterator[Record]:
    """``records`` narrowed by every query filter in turn."""
    for queryfilter in queryfilters:
        records = refine_query(records, queryfilter, normalize)
    return iter(records)


def search_records(store: Store, memory_id: int | None, queryfilters: Iterable[str]) -> list[Record]:
    """Records matching every query filter, by id. All records when there are no filters."""
    return list(filter_records(_all_records(store, memory_id), queryfilters, store_normalizer(store)))


class ReplaceFind(NamedTuple):
    found: Record  # the next matching record
    result: Record  # what it becomes after the replacement (not written)
    num_matches: int  # matches after ``after_id``, this one included


def replace_find(
    store: Store, memory_id: int | None, replacefrom: str, replaceto: str, queryfilters: Iterable[str], after_id: int = 0
) -> ReplaceFind | None:
    """The first record with an id above ``after_id`` that the filters and ``replacefrom`` match."""
    normalize = store_normalizer(store)
    records = filter_records(_all_records(store, memory_id), queryfilters, normalize)
    records = refine_replacefrom(records, replacefrom, normalize)
    matches = [r for r in records if r.id > int(after_id)]
    if not matches:
        return None
    found = matches[0]
    result = do_replacement({"found": found, "replacefrom": replacefrom, "replaceto": replaceto})
    return ReplaceFind(found, result, len(matches))


def _write_replacement(store: Store, found: Record, result: Record) -> bool:
    """Store ``result`` over ``found``; a record that already had the new key is replaced.

    Returns True if such a duplicate was replaced (2.x: "There was another record with the same
    information. Replaced with your changes.").
    """
    fields = dataclasses.asdict(result)
    del fields["id"], fields["memory_id"]
    if found.last_modified == result.last_modified:
        fields["last_modified"] = utc_now()
    try:
        store.update_record(found.memory_id, found.id, fields)
        return False
    except KeyConflict:
        if store.get_setting("one_trans_per_source"):
            key, make_key = make_key_source(result), make_key_source
        else:
            key, make_key = make_key_both(result), make_key_both
        for dup in store.find_records(found.memory_id, lambda r: r.id != found.id and make_key(r) == key, None):
            store.delete_record(found.memory_id, dup.id)
        store.update_record(found.memory_id, found.id, fields)
        return True


def replace_record(
    store: Store, memory_id: int | None, record_id: int, replacefrom: str, replaceto: str
) -> tuple[Record, bool] | None:
    """Make the replacement in one record. Returns ``(stored record, replaced a duplicate)``,
    or None if the record doesn't exist (in ``memory_id``, or anywhere if it is None)."""
    if memory_id is None:
        hits = store.find_records(None, lambda r: r.id == int(record_id), 1)
        found = hits[0] if hits else None
    else:
        found = store.get_record(memory_id, int(record_id))
    if found is None:
        return None
    result = do_replacement({"found": found, "replacefrom": replacefrom, "replaceto": replaceto})
    duplicate = _write_replacement(store, found, result)
    return store.get_record(found.memory_id, found.id), duplicate


def replace_all(
    store: Store, memory_id: int | None, replacefrom: str, replaceto: str, queryfilters: Iterable[str]
) -> int:
    """Replace in every matching record; ``replaceto`` ``action:delete`` deletes them instead.

    Returns the number of records replaced or deleted.
    """
    normalize = store_normalizer(store)
    records = filter_records(_all_records(store, memory_id), queryfilters, normalize)
    records = list(refine_replacefrom(records, replacefrom, normalize))
    if replaceto == "action:delete":
        for record in records:
            store.delete_record(record.memory_id, record.id)
        return len(records)
    for found in records:
        current = store.get_record(found.memory_id, found.id)
        if current is None:  # replaced away as a duplicate of an earlier one
            continue
        result = do_replacement({"found": current, "replacefrom": replacefrom, "replaceto": replaceto})
        _write_replacement(store, current, result)
    return len(records)


__all__ = [
    "PAGE_RANGE", "PAGE_SIZE", "ReplaceFind", "SearchQuery", "do_replacement", "exclude",
    "filter_records", "format_num", "get_page_range", "get_queryfilters", "make_querylink",
    "make_tmx_filename", "make_xml_filename", "mem_truther", "refine_query", "refine_replacefrom",
    "replace_all", "replace_find", "replace_record", "search_records", "set_pagination",
    "slice_recs", "smooth_queryfilters", "store_normalizer", "term_to_date",
]

