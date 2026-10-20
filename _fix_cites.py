"""Rewrite the doc's engine.py citations from semantic anchors."""

from __future__ import annotations

from pathlib import Path

DOC = Path("docs/testing/baseline-comparison.tdd.md")
ENGINE = Path("src/autofix_os/verification/engine.py")

#: old citation -> (start anchor, end anchor). The end anchor is the line the
#: citation ends on; None means the end anchor is the start anchor. An end
#: anchor prefixed with "LAST:" is the last such line after the start.
ANCHORS: list[tuple[str, str, str | None]] = [
    ("engine.py:106", "_USABLE_EXIT_CODES = (0, 1, 2)", None),
    ("engine.py:119-142", "    def to_dict(self) -> dict[str, Any]:", "        }"),
    ("engine.py:136-142", '                    "baseline_result": (', "                },"),
    ("engine.py:218", "    executed_ids: frozenset[str] = frozenset()", None),
    ("engine.py:218-220", "    executed_ids: frozenset[str] = frozenset()", "    collected: dict[str, str] = field(default_factory=dict)"),
    ("engine.py:223-227", "    def ok(self) -> bool:", "        )"),
    ("engine.py:244-256", "def _test_id(case: ET.Element, root: Path | None = None) -> str:", '    return "::".join(part for part in (file_key, class_part, name) if part)'),
    ("engine.py:259-295", "def _parse_pytest_report(", "    return frozenset(failing), executed, frozenset(executed_ids), outcomes"),
    ("engine.py:278-295", "    outcomes: dict[str, str] = {}", "    return frozenset(failing), executed, frozenset(executed_ids), outcomes"),
    ("engine.py:316", "        self._baseline_cache: dict[tuple[str, str], _TestRun] = {}", None),
    ("engine.py:554-630", "    def _pytest_run(self, worktree: Path, timeout: int | None = None) -> _TestRun:", "            output=output,"),
    ("engine.py:575-592", "            self.executor.python_command(", "                *self._test_dirs(worktree),"),
    ("engine.py:581", '                "-o", "python_files=test_*.py *_test.py",', None),
    ("engine.py:586", '                "-o", "junit_family=legacy",', None),
    ("engine.py:633-665", "    def _pytest_run_clean(self, worktree: Path) -> _TestRun:", "        return paths"),
    ("engine.py:667-700", "    def _baseline_run_from_base(", 'LAST:            run_command(["git", "branch", "-D", branch], cwd=repo_path, timeout=30)'),
    ("engine.py:689-692", '            run_command(["git", "branch", "-D", branch], cwd=repo_path, timeout=30)', "            create_worktree(repo_path, branch, target, base_sha)"),
    ("engine.py:730-737", "        budget = min(900, self.config.resources.wall_clock_timeout_seconds)", "        candidate = self._pytest_run(worktree, timeout=candidate_timeout)"),
    ("engine.py:743-787", "        if baseline is None:", "        baseline_detail = ("),
    ("engine.py:748-760", "            if candidate.error:", "                )"),
    ("engine.py:761-778", "            if candidate.timed_out or candidate.executed == 0:", "                )"),
    ("engine.py:794-816", "        if not baseline.ok or baseline.executed == 0:", "                candidate=candidate_detail,"),
    ("engine.py:818-830", "        if candidate.timed_out or candidate.exit_code not in _USABLE_EXIT_CODES:", "                candidate=candidate_detail,"),
    ("engine.py:861-921", "        # A test the base commit executed and the candidate did not is not a", "        if newly_failing or vanished:"),
    ("engine.py:863", "        missing = baseline.executed_ids - candidate.executed_ids", None),
    ("engine.py:866", "        dropped = set(baseline.collected) - set(candidate.collected)", None),
    ("engine.py:866-874", "        dropped = set(baseline.collected) - set(candidate.collected)", "        vanished = missing | dropped | silenced"),
    ("engine.py:869-873", "        silenced = {", "        }"),
    ("engine.py:869-874", "        silenced = {", "        vanished = missing | dropped | silenced"),
    ("engine.py:874", "        vanished = missing | dropped | silenced", None),
    ("engine.py:875", "        newly_failing = candidate.failing - baseline.failing", None),
    ("engine.py:877", "        newly_passing = baseline.failing - candidate.failing - vanished", None),
    ("engine.py:878", "        pre_existing = candidate.failing & baseline.failing", None),
    ("engine.py:879-918", "        comparison = [", "        comparison.append(self._runtime_note())"),
    ("engine.py:895-899", "        if pre_existing:", "            )"),
    ("engine.py:900-904", "        if missing:", "            )"),
    ("engine.py:905-909", "        if dropped:", "            )"),
    ("engine.py:910-914", "        if silenced:", "            )"),
    ("engine.py:921", "        if newly_failing or vanished:", None),
    ("engine.py:1325-1341", "            cached = self._baseline_cache.get(cache_key)", "                self._baseline_cache[cache_key] = baseline_run"),
    ("engine.py:1469", "                    baseline_result=check.baseline_result,", None),
    ("engine.py:67", "from autofix_os.sandbox.seam import scanner_seam_scope", None),
    ("engine.py:935-946", "    def _run_scanner(self, adapter: Any, worktree: Path) -> ScannerResult:", "        return result"),
    ("engine.py:942", "        with scanner_seam_scope(self.executor):", None),
]


def main() -> int:
    lines = ENGINE.read_bytes().decode("utf-8").split("\r\n")

    def find(anchor: str, after: int = 1) -> int:
        last = anchor.startswith("LAST:")
        needle = anchor[5:] if last else anchor
        if last:
            for i in range(len(lines) - 1, after - 2, -1):
                if lines[i].strip() == needle.strip():
                    return i + 1
        else:
            for i in range(after - 1, len(lines)):
                if lines[i].strip() == needle.strip():
                    return i + 1
        raise SystemExit(f"anchor not found: {anchor!r}")

    doc = DOC.read_text(encoding="utf-8")
    for old, start_anchor, end_anchor in sorted(ANCHORS, key=lambda item: -len(item[0])):
        new_start = find(start_anchor)
        new_end = find(end_anchor, new_start) if end_anchor else new_start
        new = f"engine.py:{new_start}" if new_start == new_end else f"engine.py:{new_start}-{new_end}"
        if old == new:
            continue
        if f"`{old}`" not in doc:
            print(f"citation `{old}` not in the doc")
            return 1
        doc = doc.replace(f"`{old}`", f"`{new}`")
    DOC.write_text(doc, encoding="utf-8")
    print("updated", DOC)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
