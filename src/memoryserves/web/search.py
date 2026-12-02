"""Query-filter links for the search and replace pages (the web side of 2.x ``search.py``).

The data side (filters, pagination, replacement) is ``memoryserves.search``. Links here are
plain URLs with ``&``; templates escape them.
"""

import urllib.parse
from collections.abc import Iterable


def query_string(terms: Iterable[str], **extra) -> str:
    """``queryfilters=a&queryfilters=b`` (plus ``extra``), without a leading ``?``."""
    pairs = [(key, str(value)) for key, value in extra.items()]
    pairs += [("queryfilters", term) for term in terms]
    return urllib.parse.urlencode(pairs)


def querylink(terms: Iterable[str]) -> str:
    """``?queryfilters=...`` for the terms, or ``""`` when there are none."""
    qs = query_string(terms)
    return "?" + qs if qs else ""


def filter_links(queryfilters: list[str]) -> list[dict]:
    """Each filter with the link that removes it (2.x ``context["queryfilters"]``)."""
    return [
        {"term": term, "removelink": querylink([t for t in queryfilters if t != term])}
        for term in queryfilters
    ]


def as_list(value) -> list[str]:
    """A query parameter that may be absent, a string or a list, as a list of strings."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    return [str(v) for v in value if v]
