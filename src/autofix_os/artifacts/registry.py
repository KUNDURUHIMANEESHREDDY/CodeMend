"""Artifact storage, hashing, and retention registry for CodeMend."""

from __future__ import annotations

import hashlib
import json
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from autofix_os.config.redaction import redact_string
from autofix_os.db.models import Artifact
from autofix_os.security.file_modes import secure_dir, secure_file
from autofix_os.security.redaction import redact_text

#: Hard ceiling on any excerpt handed back to a caller. A report must be able to
#: quote evidence without loading a multi-megabyte artifact into memory.
MAX_EXCERPT_CHARS = 2000

#: The evidence resolution outcomes. ``not_resolvable`` means the locator names
#: one specific record and the artifact does not contain it -- a truncated
#: report, a rotated artifact -- so no excerpt can honestly be shown.
EVIDENCE_RESOLVED = "resolved"
EVIDENCE_NOT_RESOLVABLE = "not_resolvable"

#: Keys a tool's own record may use for the rule it reports.
_RULE_ID_KEYS = (
    "rule_id",
    "code",
    "ruleId",
    "test_id",
    "testId",
    "check_id",
    "checkId",
    "rule",
    "lint_code",
)

#: Keys a tool's own record may use for its own record identifier.
_RECORD_ID_KEYS = ("record_id", "recordId", "id")


def _redact_content(content: str) -> str:
    """Apply *every* redactor this project owns to text bound for storage.

    ``config.redaction.redact_string`` and ``security.redaction.redact_text``
    cover different secret shapes (the latter knows ``AKIA...`` / ``sk-...``
    forms), so storing an artifact without both leaves a gap. Artifacts are the
    longest-lived copy of raw tool output, which makes that gap the expensive
    one; callers that additionally pre-redact (see ``ScanService``) simply make
    this idempotent.
    """
    return redact_text(redact_string(content))


def compute_sha256(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _read_artifact_bytes(artifact: Artifact) -> bytes | None:
    """File bytes for *artifact*, or ``None`` when it is not on disk."""
    try:
        return Path(artifact.path).read_bytes()
    except OSError:
        return None


def confine_to_root(root: Path, candidate: str | Path) -> Path | None:
    """*candidate* resolved, or ``None`` when it escapes *root*."""
    try:
        base = Path(root).resolve()
        path = Path(candidate).resolve(strict=False)
        path.relative_to(base)
    except (OSError, ValueError):
        return None
    return path


def confined_artifact_path(artifacts_dir: Path, artifact: Artifact) -> Path | None:
    """The artifact's file, only when it resolves inside the registry root.

    ``Artifact.path`` is database state, and a database can be restored from a
    bundle that the operator did not produce. A path outside the registry root
    is never read, copied or deleted: it is reported as unconfined instead.
    """
    return confine_to_root(artifacts_dir, artifact.path)


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _json_pointer_get(document: Any, pointer: str) -> Any:
    """Minimal RFC 6901 JSON-pointer lookup; ``None`` when it does not resolve."""
    if not pointer.startswith("/"):
        return None
    node = document
    for raw_token in pointer[1:].split("/"):
        token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            if token not in node:
                return None
            node = node[token]
        elif isinstance(node, list):
            try:
                index = int(token)
            except ValueError:
                return None
            if index < 0 or index >= len(node):
                return None
            node = node[index]
        else:
            return None
    return node


def _parse_json_object(text: str) -> dict[str, Any] | None:
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        return None
    return document if isinstance(document, dict) else None


def _stdout_line_excerpt(content: str, locator: dict[str, Any]) -> str | None:
    """Excerpt the captured ``stdout`` of a scanner-raw envelope by line number.

    Only meaningful when the locator explicitly indexes the raw output (for
    example ``{"stdout": true, "line": 3}``); a finding locator's line numbers
    index the *source file*, so those go through :func:`_extract_tool_record`.
    """
    if not locator.get("stdout"):
        return None
    start = _positive_int(locator.get("line"))
    if start is None:
        return None
    envelope = _parse_json_object(content)
    if envelope is None:
        return None
    stdout = envelope.get("stdout")
    if not isinstance(stdout, str) or not stdout:
        return None
    end = _positive_int(locator.get("end_line")) or start
    if end < start:
        end = start
    lines = stdout.splitlines()
    return "\n".join(lines[start - 1 : end])[:MAX_EXCERPT_CHARS] or None


def _finding_records(stdout: str) -> list[dict[str, Any]]:
    """The top-level list of finding objects a scanner wrote to stdout."""
    try:
        records = json.loads(stdout)
    except json.JSONDecodeError:
        return []
    if not isinstance(records, list):
        return []
    return [record for record in records if isinstance(record, dict)]


def _normalize_locator(locator: Any) -> dict[str, Any]:
    """The locator inside *locator*, whatever shape the caller passed.

    The stored evidence column holds the whole evidence payload, whose
    ``locator`` key is the locator itself; a caller that already unwrapped it
    passes the locator directly. The rule id may sit beside the locator (in
    the evidence payload) or inside it.
    """
    if not isinstance(locator, dict):
        return {}
    nested = locator.get("locator")
    if not isinstance(nested, dict):
        return dict(locator)
    merged = dict(nested)
    for key in ("rule_id", "record_id"):
        value = locator.get(key)
        if value is not None and merged.get(key) is None:
            merged[key] = value
    return merged


def _identifier(value: Any) -> str | None:
    """A non-empty identifier, trimmed."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _record_identifiers(record: dict[str, Any]) -> set[str]:
    """The identifiers a tool's own record carries, lower-cased for comparison."""
    identifiers: set[str] = set()
    for key in _RULE_ID_KEYS + _RECORD_ID_KEYS:
        text = _identifier(record.get(key))
        if text:
            identifiers.add(text.casefold())
    return identifiers


def _names_a_record(locator: dict[str, Any]) -> bool:
    """True when the locator identifies one specific record in the artifact."""
    return bool(_identifier(locator.get("rule_id")) or _identifier(locator.get("record_id")))


def _claims_a_findings_list(stdout: str) -> bool:
    """True when the tool's output claims to be a list of finding records."""
    return stdout.lstrip().startswith("[")


def _record_at_line(record: dict[str, Any], line: int) -> bool:
    """True when *record* reports *line*."""
    for key in ("start_line", "line", "line_number"):
        reported = record.get(key)
        if isinstance(reported, int) and reported == line:
            return True
    for key in ("location", "start"):
        nested = record.get(key)
        if isinstance(nested, dict) and nested.get("row") == line:
            return True
        if isinstance(nested, dict) and nested.get("line") == line:
            return True
    return False


def _matches_locator(
    record: dict[str, Any],
    path: str,
    line: int,
    rule_id: str | None = None,
    record_id: str | None = None,
) -> bool:
    """True when *record* is the observation the locator points at.

    A file and a line are not enough: two findings can share both (ruff
    reports F401 and EXE002 on the same line), so the rule id -- and the
    tool's own record id when it has one -- is what identifies the record. A
    locator written before this change carries neither and keeps resolving to
    the first record at that line, exactly as it always did.
    """
    filename = record.get("filename") or record.get("file_path") or record.get("path")
    if not isinstance(filename, str) or not filename:
        return False
    if filename.replace("\\", "/").split("/")[-1] != path.replace("\\", "/").split("/")[-1]:
        return False
    if not _record_at_line(record, line):
        return False
    if rule_id is None and record_id is None:
        return True
    identifiers = _record_identifiers(record)
    matches_record_id = record_id is None or record_id.casefold() in identifiers
    matches_rule_id = rule_id is None or rule_id.casefold() in identifiers
    return matches_record_id and matches_rule_id


def _extract_tool_record(content: str, locator: dict[str, Any]) -> str | None:
    """The raw tool record a finding locator points at, from a scanner envelope.

    A scanner stores its whole JSON document as the ``stdout`` string of the
    artifact envelope. The locator records the code location of the observation
    *and the rule it is about*, so this locates the record inside that
    document that is about the same file, line and rule: the excerpt a report
    shows is then the tool's own words, not a slice of the wrapper.

    A locator that names a rule (or the tool's own record id) points at
    exactly one record. When the artifact does not contain it -- a truncated
    report, a rotated artifact -- this returns ``None``: the evidence cannot
    be resolved, and somebody else's record must not stand in for it.
    """
    envelope = _parse_json_object(content)
    if envelope is None:
        return None
    stdout = envelope.get("stdout")
    if not isinstance(stdout, str) or not stdout:
        return None

    path = locator.get("path")
    line = _positive_int(locator.get("line"))
    rule_id = _identifier(locator.get("rule_id"))
    record_id = _identifier(locator.get("record_id"))
    records = _finding_records(stdout)
    if isinstance(path, str) and line is not None:
        for record in records:
            if _matches_locator(record, path, line, rule_id=rule_id, record_id=record_id):
                return json.dumps(record, indent=2, default=str)[:MAX_EXCERPT_CHARS]
        if (rule_id or record_id) and (records or _claims_a_findings_list(stdout)):
            # The locator names one record and the artifact does not have it.
            return None
    if records:
        return json.dumps(records[0], indent=2, default=str)[:MAX_EXCERPT_CHARS]
    return stdout[:MAX_EXCERPT_CHARS] or None


def _located_excerpt(content: str, locator: dict[str, Any] | None) -> str | None:
    """Slice *content* at *locator*, or ``None`` when it cannot be located.

    Supported locator shapes (all optional, missing shapes are simply ignored):

    * ``{"line": 12, "end_line": 14, "stdout": true}`` -- 1-based line span of the
      captured stdout, which is what a scanner finding normally points at;
    * ``{"json_pointer": "/findings/3"}`` -- RFC 6901 pointer when the artifact
      itself is consumed as JSON;
    * ``{"char_offset": 100, "char_length": 50}`` -- explicit byte range.
    """
    if not locator:
        return None

    pointer = locator.get("json_pointer")
    if isinstance(pointer, str) and pointer:
        try:
            document = json.loads(content)
        except json.JSONDecodeError:
            document = None
        if document is not None:
            selected = _json_pointer_get(document, pointer)
            if selected is not None:
                rendered = selected if isinstance(selected, str) else json.dumps(selected, default=str)
                return rendered[:MAX_EXCERPT_CHARS] or None

    offset = _positive_int(locator.get("char_offset"))
    if offset is not None:
        length = _positive_int(locator.get("char_length")) or MAX_EXCERPT_CHARS
        chunk = content[offset - 1 : offset - 1 + length]
        return chunk[:MAX_EXCERPT_CHARS] or None

    start = _positive_int(locator.get("line"))
    if start is None:
        return None
    end = _positive_int(locator.get("end_line")) or start
    if end < start:
        end = start
    lines = content.splitlines()
    return "\n".join(lines[start - 1 : end])[:MAX_EXCERPT_CHARS] or None


class ArtifactRegistry:
    def __init__(self, artifacts_dir: Path) -> None:
        self.artifacts_dir = artifacts_dir
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        secure_dir(self.artifacts_dir)

    def save_artifact(
        self,
        db: Session,
        run_id: str,
        artifact_type: str,
        content: str,
        attempt_id: str | None = None,
        retention_days: int = 30,
        redact: bool = True,
    ) -> Artifact:
        final_content = _redact_content(content) if redact else content
        content_bytes = final_content.encode("utf-8")
        checksum = compute_sha256(content_bytes)

        run_dir = self.artifacts_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{artifact_type}_{checksum[:12]}.txt"
        file_path = run_dir / filename
        file_path.write_bytes(content_bytes)
        secure_file(file_path)

        deadline = datetime.now(UTC) + timedelta(days=retention_days)

        artifact = Artifact(
            analysis_run_id=run_id,
            repair_attempt_id=attempt_id,
            artifact_type=artifact_type,
            path=str(file_path),
            checksum_sha256=checksum,
            size_bytes=len(content_bytes),
            redaction_state="redacted" if redact else "raw",
            retention_deadline=deadline,
        )
        db.add(artifact)
        db.commit()
        db.refresh(artifact)
        return artifact

    def get_artifact(self, db: Session, artifact_id: str) -> Artifact | None:
        return db.query(Artifact).filter(Artifact.id == artifact_id).first()

    def verify_artifact(self, artifact: Artifact) -> dict[str, Any]:
        """Re-hash a stored artifact and prove it still matches its checksum.

        Never raises for a missing or unreadable file: a deleted artifact is a
        verification *failure* (``verified=False`` plus ``reason``), because a
        report whose evidence cannot be re-read is not backed by stored evidence.
        """
        expected = artifact.checksum_sha256
        path = confined_artifact_path(self.artifacts_dir, artifact)
        if path is None:
            return {
                "verified": False,
                "reason": "artifact_path_outside_registry",
                "error": None,
                "path": str(artifact.path),
                "file_exists": False,
                "checksum_expected": expected,
                "checksum_actual": None,
                "size_bytes": artifact.size_bytes,
                "artifact_type": artifact.artifact_type,
                "redaction_state": artifact.redaction_state,
                "locator": None,
                "excerpt": None,
                "truncated": False,
            }
        try:
            data = path.read_bytes()
        except OSError as exc:
            return {
                "verified": False,
                "reason": "artifact_file_missing",
                "error": f"{type(exc).__name__}: {exc}",
                "path": str(path),
                "file_exists": False,
                "checksum_expected": expected,
                "checksum_actual": None,
                "size_bytes": artifact.size_bytes,
                "artifact_type": artifact.artifact_type,
                "redaction_state": artifact.redaction_state,
                "locator": None,
                "excerpt": None,
                "truncated": False,
            }

        actual = compute_sha256(data)
        verified = actual == expected
        return {
            "verified": verified,
            "reason": None if verified else "checksum_mismatch",
            "error": None,
            "path": str(path),
            "file_exists": True,
            "checksum_expected": expected,
            "checksum_actual": actual,
            "size_bytes": artifact.size_bytes,
            "artifact_type": artifact.artifact_type,
            "redaction_state": artifact.redaction_state,
            "locator": None,
            "excerpt": None,
            "truncated": False,
        }

    def resolve_evidence(
        self,
        db: Session,
        artifact_id: str | None,
        locator: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve stored evidence for an artifact id into a verifiable excerpt.

        Returns ``verified`` plus the expected/actual SHA-256 of the artifact
        file, and an ``excerpt`` sliced at *locator* (or a bounded head of the
        file when the locator cannot be applied). Every failure path -- unknown
        artifact, missing file, checksum mismatch -- is reported in the returned
        dict instead of raising, so a report renderer can always say exactly why
        a claim is unbacked.
        """
        artifact = self.get_artifact(db, artifact_id) if artifact_id else None
        if artifact is None:
            return {
                "verified": False,
                "reason": "artifact_not_found" if artifact_id else "artifact_id_missing",
                "error": None,
                "artifact_id": artifact_id,
                "path": None,
                "file_exists": False,
                "checksum_expected": None,
                "checksum_actual": None,
                "size_bytes": None,
                "artifact_type": None,
                "redaction_state": None,
                "locator": None,
                "excerpt": None,
                "truncated": False,
            }

        report = self.verify_artifact(artifact)
        report["artifact_id"] = artifact.id
        report["locator"] = locator

        data = (
            None
            if (confined := confined_artifact_path(self.artifacts_dir, artifact)) is None
            else _read_artifact_bytes(artifact)
        )
        if data is None:
            # verify_artifact already explains the failure; nothing to excerpt.
            if confined is None:
                report["reason"] = "artifact_path_outside_registry"
            return report

        text = data.decode("utf-8", errors="replace")
        # The stored evidence column holds the whole evidence payload; the
        # locator itself is the part that addresses the artifact.
        resolved_locator = _normalize_locator(locator)
        # A scanner-raw finding locator carries a source location, not an offset
        # into the raw output, so the tool's own record of that observation is
        # the honest excerpt. Only an explicit output-addressing locator (a JSON
        # pointer, or ``stdout``/``char_offset`` keys) addresses the file itself.
        addresses_output = (
            resolved_locator.get("stdout") is not None
            or resolved_locator.get("char_offset") is not None
            or isinstance(resolved_locator.get("json_pointer"), str)
        )
        excerpt = None if addresses_output else _extract_tool_record(text, resolved_locator)
        if excerpt is None and not addresses_output and _names_a_record(resolved_locator):
            # The locator names one specific record and the artifact does not
            # contain it: the report is truncated, or the artifact was rotated.
            # Another finding's record would be a lie, so the evidence is
            # reported as unresolvable instead of quoted.
            report["excerpt"] = None
            report["resolution"] = EVIDENCE_NOT_RESOLVABLE
            report["truncated"] = True
            return report
        if excerpt is None:
            excerpt = _located_excerpt(text, resolved_locator)
        if excerpt is None:
            excerpt = _stdout_line_excerpt(text, resolved_locator)
        if excerpt is None:
            excerpt = text[:MAX_EXCERPT_CHARS] or None

        report["excerpt"] = excerpt
        report["resolution"] = EVIDENCE_RESOLVED
        report["truncated"] = len(text) > len(excerpt or "")
        return report

    def list_artifacts(self, db: Session, run_id: str) -> list[Artifact]:
        return db.query(Artifact).filter(Artifact.analysis_run_id == run_id).all()

    def export_bundle(self, db: Session, run_id: str, output_archive: Path) -> Path:
        artifacts = self.list_artifacts(db, run_id)
        manifest: dict[str, Any] = {
            "run_id": run_id,
            "exported_at": datetime.now(UTC).isoformat(),
            "artifacts_count": len(artifacts),
            "manifest": [],
        }

        with tarfile.open(output_archive, "w:gz") as tar:
            for art in artifacts:
                art_path = confined_artifact_path(self.artifacts_dir, art)
                if art_path is not None and art_path.exists():
                    arcname = f"artifacts/{art.artifact_type}/{art_path.name}"
                    tar.add(str(art_path), arcname=arcname)
                    manifest["manifest"].append(
                        {
                            "id": art.id,
                            "type": art.artifact_type,
                            "checksum_sha256": art.checksum_sha256,
                            "size_bytes": art.size_bytes,
                            "archive_path": arcname,
                        }
                    )

            manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
            import io
            tarinfo = tarfile.TarInfo(name="manifest.json")
            tarinfo.size = len(manifest_bytes)
            tarinfo.mtime = int(datetime.now(UTC).timestamp())
            tar.addfile(tarinfo, io.BytesIO(manifest_bytes))

        return output_archive
