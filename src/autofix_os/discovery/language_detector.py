"""Language and framework detection for a repository."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# Extension -> language
EXT_LANGUAGE = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".jsx": "javascript",
    ".java": "java",
    ".kt": "kotlin",
    ".go": "go",
    ".rs": "rust",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
    ".c": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".h": "c",
    ".hpp": "cpp",
}

MANIFESTS = {
    "pyproject.toml": "python",
    "requirements.txt": "python",
    "setup.py": "python",
    "Pipfile": "python",
    "package.json": "javascript",
    "pom.xml": "java",
    "build.gradle": "java",
    "build.gradle.kts": "kotlin",
    "go.mod": "go",
    "Cargo.toml": "rust",
    "Gemfile": "ruby",
    "composer.json": "php",
}

IGNORED_DIRS = {
    ".git",
    "node_modules",
    "vendor",
    "venv",
    ".venv",
    "__pycache__",
    "dist",
    "build",
    "target",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
}


@dataclass
class DiscoveryResult:
    languages: list[str] = field(default_factory=list)
    manifests: list[str] = field(default_factory=list)
    test_dirs: list[str] = field(default_factory=list)
    unsupported: bool = False
    notes: list[str] = field(default_factory=list)


def discover(path: Path) -> DiscoveryResult:
    result = DiscoveryResult()
    if not path.exists() or not path.is_dir():
        result.unsupported = True
        result.notes.append("path does not exist or is not a directory")
        return result

    found_langs: set[str] = set()
    found_manifests: list[str] = []

    for entry in path.rglob("*"):
        # skip ignored dirs
        if any(part in IGNORED_DIRS for part in entry.parts):
            continue
        if entry.is_file():
            if entry.name in MANIFESTS:
                found_manifests.append(str(entry.relative_to(path)))
                found_langs.add(MANIFESTS[entry.name])
            lang = EXT_LANGUAGE.get(entry.suffix.lower())
            if lang:
                found_langs.add(lang)

    result.languages = sorted(found_langs)
    result.manifests = sorted(found_manifests)

    # test dirs
    for candidate in ("tests", "test", "spec"):
        d = path / candidate
        if d.is_dir():
            result.test_dirs.append(candidate)

    if not result.languages and not result.manifests:
        result.unsupported = True
        result.notes.append("no supported languages or manifests detected")

    return result


def detect_languages(path: Path) -> dict[str, float]:
    res = discover(path)
    if not res.languages:
        return {}
    return {lang: round(1.0 / len(res.languages), 2) for lang in res.languages}