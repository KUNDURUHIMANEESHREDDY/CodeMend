"""Trusted offline oracle for historical Click/Typer make_metavar call shape.

Runs inside a no-network read-only container against the selected Click
snapshot at /workspace. Return 0 when the call works, 20 only when the
required ctx argument causes the specific TypeError, otherwise 30.
"""
import sys

sys.path.insert(0, "/workspace/src")

try:
    from click.core import Option
except Exception:
    raise SystemExit(30) from None

try:
    result = Option(["--sample"]).make_metavar()
except TypeError as exc:
    message = str(exc)
    if "ctx" in message and ("required" in message or "argument" in message):
        raise SystemExit(20) from None
    raise SystemExit(30) from None
except Exception:
    raise SystemExit(30) from None

raise SystemExit(0 if isinstance(result, str) else 30)
