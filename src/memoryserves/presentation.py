"""Templates and the helpers they use, ported from 2.1.3's ``presentation.py`` (design 5.2.5).

Every template expression is HTML-escaped (``default_filters=['h']``). The only ways to put
markup on a page are:

- the ``rich`` filter, for record ``source``/``trans``/``context``: ``${record.source | n, rich}``.
  It keeps a fixed set of formatting tags (``RICH_TAGS``), shows any other tag as text, and
  drops disallowed attributes;
- ``Markup`` values built in this module from escaped parts (``render_messages``,
  ``post_button``, ``hidden_csrf``).

``tests/test_web_security.py`` checks that templates use ``| n`` only as ``| n, rich``.
"""

import html
import logging
import os
import re
from collections.abc import Iterable, Mapping
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import nh3
from mako.lookup import TemplateLookup
from markupsafe import Markup

from memoryserves import __version__
from memoryserves.settings import APP_FOLDER

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

# Felix record formatting (design 5.2.5), plus <p> and <a href> (step 05 finding: Felix's HTML
# record editor inserts <p>, its Word add-in writes <P> paragraphs, and its Excel import writes
# <a href> hyperlinks). See the step 05 execution record.
RICH_TAGS = frozenset({"b", "i", "u", "sub", "sup", "br", "span", "font", "p", "a"})
RICH_ATTRIBUTES = {"span": {"style"}, "font": {"color", "face", "size"}, "a": {"href"}}
# CSS properties kept in a span's style (Felix writes "background:"); anything else, such as
# position or display, is dropped so record text can't overlay the page. A style that calls any
# CSS function other than a colour function (``url(``, ``image-set(``...) or uses a CSS escape is
# dropped whole, so viewing a record never fetches anything.
RICH_STYLE_PROPERTIES = frozenset({
    "background", "background-color", "color", "font-family", "font-size", "font-style",
    "font-weight", "text-decoration", "vertical-align",
})  # fmt: skip
RICH_URL_SCHEMES = frozenset({"http", "https", "mailto"})
_CSS_FUNCTION = re.compile(r"([\w-]*)\s*\(")
_COLOUR_FUNCTIONS = frozenset({"rgb", "rgba", "hsl", "hsla"})


def _is_absolute_url(value: str) -> bool:
    """Only absolute ``http(s)://host`` and ``mailto:`` links: relative and protocol-relative
    links would point into this site (``/users/logout``) or at a host chosen by the record."""
    value = value.strip()
    parts = urlsplit(value)
    scheme = parts.scheme.lower()
    if scheme in ("http", "https"):
        return bool(parts.netloc) and value[len(scheme):].startswith("://")
    return scheme == "mailto" and bool(parts.path)


def _style_is_inert(value: str) -> bool:
    if "\\" in value or "/*" in value:
        return False
    return all(m.group(1).lower() in _COLOUR_FUNCTIONS for m in _CSS_FUNCTION.finditer(value))


def _attribute_filter(element: str, attribute: str, value: str) -> str | None:
    if element == "a" and attribute == "href":
        return value if _is_absolute_url(value) else None
    if attribute == "style":
        return value if _style_is_inert(value) else None
    return value


class _TagEscaper(HTMLParser):
    """Escapes every tag, comment and declaration except ``RICH_TAGS``, so a disallowed tag
    shows as text (``<script>`` reads ``&lt;script&gt;``) instead of vanishing."""

    def __init__(self):
        super().__init__(convert_charrefs=True)  # data arrives decoded and is re-escaped
        self.out: list[str] = []

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text() or ""
        self.out.append(raw if tag in RICH_TAGS else html.escape(raw, quote=False))

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        raw = f"</{tag}>"
        self.out.append(raw if tag in RICH_TAGS else html.escape(raw, quote=False))

    def handle_data(self, data):
        self.out.append(html.escape(data, quote=False))

    def handle_comment(self, data):
        self.out.append(html.escape(f"<!--{data}-->", quote=False))

    def handle_decl(self, decl):
        self.out.append(html.escape(f"<!{decl}>", quote=False))

    def handle_pi(self, data):
        self.out.append(html.escape(f"<?{data}>", quote=False))

    def unknown_decl(self, data):
        self.out.append(html.escape(f"<![{data}]>", quote=False))


def _escape_disallowed_tags(text: str) -> str:
    parser = _TagEscaper()
    parser.feed(text)
    parser.close()
    return "".join(parser.out)


def rich(text) -> Markup:
    """Record text as safe HTML: ``RICH_TAGS`` (with ``RICH_ATTRIBUTES``) are kept, other tags
    are shown as text, and nh3 then sanitises the result."""
    if text is None:
        return Markup("")
    cleaned = nh3.clean(
        _escape_disallowed_tags(str(text)),
        tags=set(RICH_TAGS),
        attributes={tag: set(attrs) for tag, attrs in RICH_ATTRIBUTES.items()},
        filter_style_properties=set(RICH_STYLE_PROPERTIES),
        url_schemes=set(RICH_URL_SCHEMES),
        attribute_filter=_attribute_filter,
    )
    return Markup(cleaned)


def format_num(num) -> str:
    """A count with comma thousands separators (``1,001``); anything not a number as text.

    2.x used the user's locale (``setlocale`` on every call); that isn't thread-safe in a
    threaded server, so 3.x always groups with commas.

    >>> format_num("spam日本語")
    'spam日本語'
    """
    try:
        inum = int(num)
    except (ValueError, TypeError):
        return str(num)
    return f"{inum:,}"


def module_directory() -> Path | None:
    r"""Where Mako keeps compiled template modules: ``%LOCALAPPDATA%\Memory Serves 3\templates-<version>``.

    Not 2.x's ``%LOCALAPPDATA%\MemoryServes``: 3.x creates none of 2.x's folders (``settings.APP_FOLDER``).

    Compiled modules are imported as code, so the folder must be writable only by the account
    running the server. That's the per-user local app data folder (for a server running as SYSTEM,
    SYSTEM's own profile), never the shared temp folder and never the install folder. The folder
    is per version, so an upgrade never runs modules compiled from older templates. Without
    ``%LOCALAPPDATA%`` (None) templates are compiled in memory and nothing is written.
    """
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    return Path(local) / APP_FOLDER / f"templates-{__version__}"


def usable_module_directory() -> Path | None:
    """``module_directory()`` if it can be created and written, else None (compiled in memory).

    A read-only or odd service profile must not turn every page into a 500, so the folder is
    probed once at start-up and a warning is logged when it can't be used."""
    folder = module_directory()
    if folder is None:
        return None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".write-probe"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        logger.warning("Can't write compiled templates to %s (%s); they are compiled in memory instead", folder, exc)
        return None
    return folder


_module_directory = usable_module_directory()
_lookup = TemplateLookup(
    directories=[str(TEMPLATE_DIR)],
    module_directory=str(_module_directory) if _module_directory else None,
    default_filters=["h"],
    imports=["from memoryserves.presentation import rich"],
    output_encoding="utf-8",
    encoding_errors="replace",
    input_encoding="utf-8",
    strict_undefined=False,
)


def lookup() -> TemplateLookup:
    return _lookup


def render(template: str, context: Mapping) -> bytes:
    """The template rendered with ``context``, as UTF-8 bytes."""
    return _lookup.get_template(template).render(**context)


# ---------------------------------------------------------------------------- markup helpers

_MESSAGE_FORMATS = {
    "success": '<div class="success">{text}{link}</div>',
    "info": (
        '<div class="ui-widget" style="margin-top: 10px; margin-bottom: 10px;">'
        '<div class="ui-state-highlight ui-corner-all" style="padding: 0 .7em;">'
        '<p><span class="ui-icon ui-icon-info" style="float: left; margin-right: .3em; margin-top: .3em"></span>'
        "{text}{link}</p></div></div>"
    ),
    "error": (
        '<div class="ui-widget" style="margin-top: 10px; margin-bottom: 10px;">'
        '<div class="ui-state-error ui-corner-all" style="padding: 0 .7em;">'
        '<p><span class="ui-icon ui-icon-alert" style="float: left; margin-right: .3em; margin-top: .3em"></span>'
        "{text}{link}</p></div></div>"
    ),
}


def render_messages(messages: Iterable) -> Markup:
    """Flash messages ``(kind, text[, (href, label)])`` as HTML; every part is escaped."""
    parts = []
    for message in messages:
        kind, text = message[0], message[1]
        link = Markup("")
        if len(message) > 2 and message[2]:
            href, label = message[2]
            link = Markup(' <a href="{}" style="color:blue">{}</a>').format(href, label)
        fmt = Markup(_MESSAGE_FORMATS.get(kind, _MESSAGE_FORMATS["info"]))
        parts.append(fmt.format(text=text, link=link))
    return Markup("\n").join(parts)


def hidden_csrf(token: str) -> Markup:
    return Markup('<input type="hidden" name="csrf_token" value="{}" />').format(token)


def post_button(action: str, label: str, *, csrf_token: str, form_id: str | None = None,
                button_class: str = "linkbutton", **fields) -> Markup:
    """A one-button POST form (replaces 2.x GET links that changed data). Values are escaped."""
    hidden = [hidden_csrf(csrf_token)]
    hidden += [Markup('<input type="hidden" name="{}" value="{}" />').format(k, v) for k, v in fields.items()]
    id_attr = Markup(' id="{}"').format(form_id) if form_id else Markup("")
    return Markup(
        '<form method="post" action="{action}" class="inline"{id_attr}>{hidden}'
        '<button type="submit" class="{button_class}">{label}</button></form>'
    ).format(action=action, id_attr=id_attr, hidden=Markup("").join(hidden), button_class=button_class, label=label)
