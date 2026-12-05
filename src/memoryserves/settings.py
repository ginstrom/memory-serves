"""Preference defaults and normalization, ported from 2.1.3's ``settings.py``.

2.x kept preferences in a pickled ``prefs.pickle`` file and a module-level ``normalize``
function. Preferences now live in the store's ``settings`` table (``Store.get_setting``), and the
normalizer is built from them on demand with ``make_normalizer``. The data folder and the
CherryPy configuration are step 05's.
"""

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

from memoryserves import matching

PORT = 8765  # 2.x Settings.PORT
# The folder 3.x keeps its files in, under %ProgramData% (data, logs) and %LOCALAPPDATA% (compiled templates).
# Not 2.x's "MemoryServes": 2.1.3 uses %ProgramData%\MemoryServes whenever it exists, so a 3.x that created it
# would make a reinstalled 2.1.3 ignore its data in %LOCALAPPDATA%\MemoryServes (review finding 3).
APP_FOLDER = "Memory Serves 3"
NUM_THREADS = 5  # 2.x Settings.NUM_THREADS
MAX_NUM_RESULTS = 20  # 2.x Settings.MAX_NUM_RESULTS

NORMALIZE_KEYS = ("normalize_case", "normalize_width", "normalize_hira")

# Store settings with a built-in default. ``privileges`` (step 04), ``legacy_import_report``
# (step 06) and ``data_folder`` (step 05) have none here.
DEFAULTS: dict[str, Any] = {
    "normalize_case": True,
    "normalize_width": True,
    "normalize_hira": True,
    "one_trans_per_source": False,
}


def normalize_flags(prefs: Mapping[str, Any]) -> dict[str, bool]:
    """``matching.normalize`` keyword flags from preferences; a missing key is off (as in 2.x)."""
    return {
        "case": bool(prefs.get("normalize_case")),
        "width": bool(prefs.get("normalize_width")),
        "hira": bool(prefs.get("normalize_hira")),
    }


def make_normalizer(prefs: Mapping[str, Any]) -> Callable[[str], str]:
    """The text normalizer for ``prefs``: ``matching.normalize`` with the flags they turn on.

    Tags are always stripped. 2.x applied width, case and kana folding in a different order than
    Felix; ``matching.normalize`` follows Felix (contract C3).
    """
    return partial(matching.normalize, **normalize_flags(prefs))


DEFAULT_NORMALIZER = make_normalizer(DEFAULTS)
