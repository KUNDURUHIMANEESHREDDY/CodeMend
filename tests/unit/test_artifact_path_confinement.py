"""``Artifact.path`` is database state and must stay inside the registry root.

A backup bundle can be restored from untrusted storage and its database rows
carry absolute paths. Reading, exporting or deleting whatever such a row names
would turn a restore into arbitrary file access, so every consumer confines the
path to the registry's own directory first.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

from autofix_os.artifacts.registry import ArtifactRegistry, confined_artifact_path


def _artifact(path: Path, content: bytes) -> SimpleNamespace:
    return SimpleNamespace(
        path=str(path),
        checksum_sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content),
        artifact_type="scanner_raw",
        redaction_state="redacted",
    )


def test_a_path_outside_the_registry_is_not_read(tmp_path: Path) -> None:
    registry = ArtifactRegistry(tmp_path / "artifacts")
    outside = tmp_path / "outside.txt"
    outside.write_text("not an artifact", encoding="utf-8")

    report = registry.verify_artifact(_artifact(outside, outside.read_bytes()))

    assert report["verified"] is False
    assert report["reason"] == "artifact_path_outside_registry"
    assert report["excerpt"] is None
    assert confined_artifact_path(registry.artifacts_dir, _artifact(outside, b"x")) is None


def test_a_path_inside_the_registry_still_verifies(tmp_path: Path) -> None:
    registry = ArtifactRegistry(tmp_path / "artifacts")
    inside = registry.artifacts_dir / "run-1" / "raw.txt"
    inside.parent.mkdir(parents=True)
    inside.write_text("tool output", encoding="utf-8")

    report = registry.verify_artifact(_artifact(inside, inside.read_bytes()))

    assert report["verified"] is True
    assert report["reason"] is None
