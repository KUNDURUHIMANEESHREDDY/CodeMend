"""Trusted offline oracle for the historical Click/Typer make_metavar call shape.

Does not import Typer or execute arbitrary test commands. Runs inside a
no-network, read-only Docker sandbox against the snapshot at /workspace.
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

if isinstance(result, str):
    raise SystemExit(0)
raise SystemExit(30)
