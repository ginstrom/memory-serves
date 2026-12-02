"""The web UI: the 2.1.3 pages ported to Python 3, the store and ``auth``."""

from pathlib import Path

from memoryserves import presentation

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def error_page(state, status: int, message: str) -> bytes:
    """A plain error page (used where the normal page context isn't available)."""
    from memoryserves.web import context

    page = presentation.render("error.html", context.init_context(
        state, title=f"Memory Serves :: Error {status}", status=status, message=message
    ))  # fmt: skip
    return page
