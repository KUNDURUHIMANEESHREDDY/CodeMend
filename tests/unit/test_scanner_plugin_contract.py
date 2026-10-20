"""Runtime contract tests for the scanner plug-in boundary (audit finding R3).

``typing.Protocol`` is erased at runtime, so these tests pin the checks that make
the adapter seam a real contract: a plug-in with a stale parser contract or a
missing member is refused at load time, a malformed ``ScannerResult`` becomes an
explicit scanner error instead of an empty finding list, and one broken plug-in
can neither abort a scan nor suppress another plug-in's findings.

The contract keeps the established adapter shape -- ``version`` is an attribute
set by ``is_available()`` in every shipped adapter -- while also accepting the
``version()`` / ``is_applicable()`` spellings from the spec sketch.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from autofix_os.scanners.adapter import (
    PARSER_CONTRACT_VERSION,
    ParserContractMismatch,
    ScannerContractError,
    ScannerResult,
    ScannerSpec,
    produced_result,
    validate_scanner_result,
    verify_scanner_plugin,
)
from autofix_os.scanners.registry import (
    SCANNER_REGISTRY,
    ContractedAdapter,
    default_scanners,
    select_scanners,
)


# ------------------------------------------------------------------ #
# Test plug-ins
# ------------------------------------------------------------------ #
def _spec(scanner_id: str, *, parser_version: str = PARSER_CONTRACT_VERSION) -> ScannerSpec:
    return ScannerSpec(
        scanner_id=scanner_id,
        display_name=f"Plugin {scanner_id}",
        category="lint",
        parser_version=parser_version,
    )


class GoodPlugin:
    """Minimal conforming plug-in: no subprocess, deterministic findings."""

    name = "good"
    spec = _spec("good")
    version = "1.2.3"

    def __init__(self) -> None:
        self.calls = 0

    def is_available(self) -> bool:
        return True

    def run(
        self, repo_path: str, timeout: int = 300, *, languages: Any = None
    ) -> ScannerResult:
        self.calls += 1
        return ScannerResult(
            scanner_name=self.name,
            scanner_version=self.version,
            findings=[{"rule_id": "GOOD001", "severity": "high", "title": "real finding"}],
        )


class StalePlugin(GoodPlugin):
    """A plug-in built against an older parser contract."""

    name = "stale"
    spec = _spec("stale", parser_version="phase2.scanner.v0")
    run_count = 0

    def run(
        self, repo_path: str, timeout: int = 300, *, languages: Any = None
    ) -> ScannerResult:
        type(self).run_count += 1
        return super().run(repo_path, timeout=timeout, languages=languages)


class RaisingPlugin(GoodPlugin):
    """A plug-in whose implementation crashes."""

    name = "raising"
    spec = _spec("raising")

    def run(
        self, repo_path: str, timeout: int = 300, *, languages: Any = None
    ) -> ScannerResult:
        raise RuntimeError("kaput")


class RaisingAvailabilityPlugin(GoodPlugin):
    """A plug-in whose availability probe crashes."""

    name = "raising-availability"
    spec = _spec("raising-availability")

    def is_available(self) -> bool:
        raise OSError("probe failed")


class RawPlugin(GoodPlugin):
    """A plug-in that returns whatever a broken implementation produced."""

    name = "raw"
    spec = _spec("raw")
    payload: Any = None

    def run(self, repo_path: str, timeout: int = 300, *, languages: Any = None) -> Any:
        return self.payload


class NoNamePlugin(GoodPlugin):
    name = ""


class NoSpecPlugin(GoodPlugin):
    spec = None


class NoVersionPlugin:
    """Conforming except that it never declares a version."""

    name = "no-version"
    spec = _spec("no-version")

    def is_available(self) -> bool:
        return True

    def run(
        self, repo_path: str, timeout: int = 300, *, languages: Any = None
    ) -> ScannerResult:
        return ScannerResult(scanner_name=self.name)


class NoApplicabilityPlugin(GoodPlugin):
    is_available = None


class NoRunPlugin(GoodPlugin):
    run = None


class MismatchedSpecPlugin(GoodPlugin):
    name = "mismatched"
    spec = _spec("some-other-scanner")


class VersionMethodPlugin(GoodPlugin):
    """Declares the spec sketch's ``version()`` method instead of an attribute."""

    name = "version-method"
    spec = _spec("version-method")

    def version(self) -> str:
        return "9.9.9"


class ApplicablePlugin(GoodPlugin):
    """Declares the spec sketch's ``is_applicable(repo)`` instead of ``is_available()``."""

    name = "applicable"
    spec = _spec("applicable")
    is_available = None

    def is_applicable(self, repo: Any) -> bool:
        return True


# ------------------------------------------------------------------ #
# Load-time contract
# ------------------------------------------------------------------ #
def test_all_registered_adapters_satisfy_the_runtime_contract():
    """The eleven shipped adapters must keep passing untouched."""
    for adapter_class in SCANNER_REGISTRY.values():
        verify_scanner_plugin(adapter_class())


def test_version_method_and_is_applicable_spellings_are_accepted():
    verify_scanner_plugin(VersionMethodPlugin())
    verify_scanner_plugin(ApplicablePlugin())


@pytest.mark.parametrize(
    ("plugin", "fragment"),
    [
        (NoNamePlugin(), "non-empty string 'name'"),
        (NoSpecPlugin(), "ScannerSpec 'spec'"),
        (NoVersionPlugin(), "missing 'version'"),
        (NoApplicabilityPlugin(), "is_applicable()/is_available()"),
        (NoRunPlugin(), "missing run()"),
        (MismatchedSpecPlugin(), "does not match 'name'"),
    ],
)
def test_incomplete_plugin_is_refused(plugin: Any, fragment: str):
    with pytest.raises(ScannerContractError) as exc:
        verify_scanner_plugin(plugin)
    assert fragment in str(exc.value)


def test_parser_contract_mismatch_is_a_typed_error_naming_both_versions():
    with pytest.raises(ParserContractMismatch) as exc:
        verify_scanner_plugin(StalePlugin())
    assert exc.value.scanner == "stale"
    assert exc.value.expected_version == PARSER_CONTRACT_VERSION
    assert exc.value.actual_version == "phase2.scanner.v0"
    assert PARSER_CONTRACT_VERSION in str(exc.value)
    assert "phase2.scanner.v0" in str(exc.value)


# ------------------------------------------------------------------ #
# Result-time contract
# ------------------------------------------------------------------ #
def test_valid_result_is_returned_unchanged():
    result = ScannerResult(
        scanner_name="x",
        findings=[{"rule_id": "R1", "severity": "high", "title": "t", "start_line": 3}],
    )
    assert validate_scanner_result(result, expected_name="x") is result


@pytest.mark.parametrize(
    ("result", "fragment"),
    [
        ({"scanner_name": "x"}, "expected ScannerResult"),
        (ScannerResult(scanner_name="other"), "does not match"),
        (ScannerResult(scanner_name="x", status="bogus"), "not a scanner status"),
        (
            ScannerResult(scanner_name="x", status="failed", findings=[{"rule_id": "R", "severity": "high"}]),
            "carries findings",
        ),
        (ScannerResult(scanner_name="x", findings=("not", "a", "list")), "expected list"),
        (ScannerResult(scanner_name="x", findings=["not-a-dict"]), "expected dict"),
        (ScannerResult(scanner_name="x", findings=[{"severity": "high"}]), "no non-empty string 'rule_id'"),
        (ScannerResult(scanner_name="x", findings=[{"rule_id": "R", "severity": "nonsense"}]), "severity"),
        (ScannerResult(scanner_name="x", findings=[{"rule_id": "R", "severity": "high", "title": 7}]), "title"),
        (ScannerResult(scanner_name="x", findings=[{"rule_id": "R", "severity": "high", "start_line": "7"}]), "int or None"),
        (
            ScannerResult(scanner_name="x", findings=[{"rule_id": "R", "severity": "high", "extra": {1, 2}}]),
            "not JSON-serialisable",
        ),
        (ScannerResult(scanner_name="x", duration_seconds=float("inf")), "not JSON-serialisable"),
    ],
)
def test_malformed_result_is_rejected(result: Any, fragment: str):
    with pytest.raises(ScannerContractError) as exc:
        validate_scanner_result(result, expected_name="x")
    assert fragment in str(exc.value)


def test_result_with_foreign_parser_contract_is_rejected():
    with pytest.raises(ParserContractMismatch) as exc:
        validate_scanner_result(
            ScannerResult(scanner_name="x", parser_version="phase2.scanner.v0"), expected_name="x"
        )
    assert exc.value.expected_version == PARSER_CONTRACT_VERSION
    assert exc.value.actual_version == "phase2.scanner.v0"


# ------------------------------------------------------------------ #
# Wrapper behaviour (what the registry hands to the scan)
# ------------------------------------------------------------------ #
def test_contracted_adapter_delegates_name_spec_version_and_availability():
    wrapped = ContractedAdapter(GoodPlugin())
    assert wrapped.contract_error is None
    assert wrapped.name == "good"
    assert wrapped.spec is not None
    assert wrapped.spec.scanner_id == "good"
    assert wrapped.version == "1.2.3"
    assert wrapped.is_available() is True


def test_malformed_result_is_an_error_not_an_empty_clean_list(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.WARNING, logger="autofix_os.scanners.registry")
    plugin = RawPlugin()
    plugin.payload = {"status": "completed", "findings": []}
    result = ContractedAdapter(plugin).run(".")

    assert result.status == "failed"
    assert result.findings == []
    assert result.reason == "invalid-result"
    assert result.error is not None and "expected ScannerResult" in result.error
    # an empty finding list is only clean when the scanner actually ran
    assert produced_result(result.status) is False
    assert result.is_clean is False
    assert "rejected" in caplog.text


def test_malformed_findings_are_reported_not_normalised():
    plugin = RawPlugin()
    plugin.payload = ScannerResult(
        scanner_name="raw", findings=[{"rule_id": "R1", "severity": "apocalyptic"}]
    )
    result = ContractedAdapter(plugin).run(".")
    assert result.status == "failed"
    assert result.findings == []
    assert result.error is not None and "severity" in result.error


def test_exception_is_converted_to_a_failure_and_logged(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.WARNING, logger="autofix_os.scanners.registry")
    result = ContractedAdapter(RaisingPlugin()).run(".")
    assert result.status == "failed"
    assert result.reason == "adapter-exception"
    assert result.error is not None and "RuntimeError: kaput" in result.error
    assert result.is_clean is False
    assert "raised RuntimeError" in caplog.text


def test_unavailable_probe_is_a_failure_not_an_abort(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.WARNING, logger="autofix_os.scanners.registry")
    wrapped = ContractedAdapter(RaisingAvailabilityPlugin())
    assert wrapped.contract_error is None
    assert wrapped.is_available() is False
    assert "is_available() raised OSError" in caplog.text


def test_refused_plugin_is_never_invoked():
    StalePlugin.run_count = 0
    result = ContractedAdapter(StalePlugin()).run(".")
    assert StalePlugin.run_count == 0
    assert result.status == "failed"
    assert result.reason == "plugin-contract"
    assert result.findings == []
    assert result.error is not None
    assert PARSER_CONTRACT_VERSION in result.error
    assert "phase2.scanner.v0" in result.error


# ------------------------------------------------------------------ #
# Registry load boundary and isolation
# ------------------------------------------------------------------ #
def test_registry_wraps_every_adapter_and_keeps_names():
    adapters = default_scanners()
    assert len(adapters) == len(SCANNER_REGISTRY)
    assert {adapter.name for adapter in adapters} == set(SCANNER_REGISTRY)
    assert all(adapter.contract_error is None for adapter in adapters)


def test_registry_refuses_a_stale_plugin_at_load_time(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setitem(SCANNER_REGISTRY, "stale", StalePlugin)
    caplog.set_level(logging.WARNING, logger="autofix_os.scanners.registry")

    adapters, unknown = select_scanners(["stale"])
    assert unknown == []
    (refused,) = adapters
    assert refused.name == "stale"
    assert refused.contract_error is not None
    assert PARSER_CONTRACT_VERSION in refused.contract_error
    assert "phase2.scanner.v0" in refused.contract_error
    assert "rejected" in caplog.text

    # the operator still sees it in the run: a failure, never a clean result
    result = refused.run(".")
    assert result.status == "failed"
    assert result.is_failure is True
    assert result.is_clean is False
    assert StalePlugin.run_count == 0


def test_one_broken_plugin_does_not_suppress_other_findings(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setitem(SCANNER_REGISTRY, "stale", StalePlugin)
    monkeypatch.setitem(SCANNER_REGISTRY, "raw", RawPlugin)
    caplog.set_level(logging.WARNING, logger="autofix_os.scanners.registry")

    monkeypatch.setitem(SCANNER_REGISTRY, "good", GoodPlugin)
    adapters, unknown = select_scanners(["stale", "raw", "good"])
    assert unknown == []
    results = {adapter.name: adapter.run(".") for adapter in adapters}

    # the two broken plug-ins are reported, not silently dropped ...
    assert results["stale"].status == "failed"
    assert results["raw"].status == "failed"
    for broken in ("stale", "raw"):
        assert results[broken].findings == []
        assert results[broken].is_clean is False
        assert produced_result(results[broken].status) is False
        assert results[broken].error

    # ... and the healthy plug-in's findings survive the broken ones
    good = results["good"]
    assert good.status == "completed"
    assert good.is_clean is False
    assert [finding["rule_id"] for finding in good.findings] == ["GOOD001"]
