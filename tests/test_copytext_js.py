"""The copy-connection-string button's clipboard fallback, run with Node (``node --test``).

Covers ``static/copytext.js`` with a fake clipboard and document. It doesn't cover a real
browser's clipboard permission rules; the repeatable manual check for that is in the step 09
execution record.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

JS_TEST = Path(__file__).parent / "js" / "copytext.test.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_copytext_js():
    result = subprocess.run(["node", "--test", str(JS_TEST)], check=False, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
