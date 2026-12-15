"""The opt-in host resolver must never import from the repository.

``python -m pip`` puts the current directory first on ``sys.path``, so running
it with the repository as cwd would execute a repository-controlled ``pip.py``
as the operator. The resolver runs from the wheelhouse with ``-P`` instead.
"""

from __future__ import annotations

from pathlib import Path

from autofix_os.sandbox import prefetch
from autofix_os.scanners.broker import ExecutionResult


class _Pin:
    def __init__(self, spec: str) -> None:
        self.spec = spec


def test_host_resolution_is_isolated_from_the_repository(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pip.py").write_text("raise SystemExit('executed')\n", encoding="utf-8")
    wheelhouse = tmp_path / "wheelhouse"
    captured: dict[str, object] = {}

    def runner(argv: list[str], cwd: Path, env: dict[str, str]) -> ExecutionResult:
        captured["argv"] = list(argv)
        captured["cwd"] = Path(cwd)
        return ExecutionResult(0, "", "", False, 0.0, list(argv))

    exit_code, _output = prefetch._resolve_on_host(
        [_Pin("requests==2.32.0")],
        wheelhouse,
        repo=repo,
        runner=runner,
        python="python",
        platform="manylinux2014_x86_64",
        python_version="3.11",
    )

    assert exit_code == 0
    assert captured["cwd"] != repo
    assert captured["cwd"] == wheelhouse
    assert "-P" in captured["argv"]
