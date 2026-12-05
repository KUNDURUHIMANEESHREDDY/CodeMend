"""A rendered patch diff must not print a secret it contains.

The diff is repository- and model-influenced text; it is displayed with syntax
highlighting, not stored. Terminal-escape sanitisation alone is not redaction.
"""

from __future__ import annotations

import io

from rich.console import Console

from autofix_os.cli.render import render_diff


def _rendered(diff_text: str) -> str:
    stream = io.StringIO()
    console = Console(record=True, width=200, file=stream, force_terminal=False)
    render_diff(diff_text, console)
    return console.export_text()


def test_a_secret_in_a_diff_is_redacted() -> None:
    out = _rendered('+api_key = "sk-live-abcdef123456"\n+print("ok")\n')
    assert "sk-live-abcdef123456" not in out
    assert "[REDACTED]" in out


def test_an_ordinary_diff_is_unchanged() -> None:
    out = _rendered("+def add(a, b):\n+    return a + b\n")
    assert "def add(a, b):" in out
    assert "return a + b" in out
