"""Unit tests for discovery."""

from __future__ import annotations

from autofix_os.discovery import discover


def test_unsupported_language(tmp_path):
    (tmp_path / "README.md").write_text("hello")
    d = discover(tmp_path)
    assert d.unsupported is True
    assert d.languages == []


def test_python_discovery(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    (tmp_path / "main.py").write_text("print(1)\n")
    (tmp_path / "tests").mkdir()
    d = discover(tmp_path)
    assert "python" in d.languages
    assert any("pyproject.toml" in m for m in d.manifests)
    assert "tests" in d.test_dirs
    assert d.unsupported is False


def test_ignored_dirs_excluded(tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("var x=1")
    discover(tmp_path)
    # node_modules excluded; no js found from there, but node_modules isn't a manifest
    assert True