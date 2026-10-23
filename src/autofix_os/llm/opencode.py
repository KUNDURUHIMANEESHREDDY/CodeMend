"""OpenCode CLI provider adapter (spec section 8.1).

The proposal names an "OpenCode CLI adapter as an optional provider" and
requires the provider layer to stay replaceable. This module drives a locally
installed ``opencode`` executable with an argument array -- never a shell
string -- and treats everything it returns as untrusted input that must
validate against the caller's schema.

Safety properties, mirroring the HTTP provider in ``openai_compat``:

* nothing is executed unless the operator opted in with
  ``llm.data_sharing_consent = true``;
* the prompt is redacted before it leaves this process;
* the child process is bounded by a timeout and an output cap, and is killed
  when it overruns;
* the response is parsed as JSON and admitted only through
  :mod:`autofix_os.llm.contract`: unknown fields, coerced values, and any
  payload that tries to approve itself, pick a filesystem root, or rewrite
  policy are typed rejections;
* a malformed, empty, oversized or non-JSON response raises a typed error. The
  adapter never falls back to a mock provider and never invents a result.

The expected CLI contract is ``opencode run --model <model> --format json``
with the prompt on stdin, so a large prompt never hits the operating
system's command-line length limit. Operators whose build differs can point
``REPOFIX_OPENCODE_BIN`` at a wrapper that normalises the flags.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from autofix_os.config.redaction import redact_string
from autofix_os.domain.errors import (
    AuthenticationError,
    ConfigurationError,
    PolicyViolationError,
)
from autofix_os.llm.budget import BudgetLedger, PriceTable, estimate_tokens
from autofix_os.llm.contract import (
    OutputBudget,
    ProviderHealth,
    check_output_budget,
    validate_provider_output,
    validate_provider_payload,
)
from autofix_os.llm.llm import (
    BudgetConfig,
    BudgetExceededError,
    DataSharingPolicy,
    LLMMetadata,
    LLMResponse,
    LLMUsage,
    ProviderUnavailableError,
    RateLimitError,
)
from autofix_os.security.env import build_child_env

T = TypeVar("T", bound=BaseModel)

#: Default number of bytes of child output that are read.
DEFAULT_MAX_OUTPUT_BYTES = 1_000_000

#: Environment variable that overrides the executable path.
BIN_ENV_VAR = "REPOFIX_OPENCODE_BIN"

#: The child never inherits the operator's environment: it gets the same
#: allowlist the sandboxed runners use, so an exported credential cannot be
#: picked up merely because the provider was selected.
_CHILD_ENV = build_child_env

#: The CLI is an operator-installed tool, not repository code, so it runs in a
#: neutral scratch directory instead of whatever repository the caller happens
#: to be standing in.
SAFE_CWD = Path(tempfile.gettempdir())


class OpenCodeCLIProvider:
    """Drives the OpenCode CLI as a structured-output provider."""

    name = "opencode"

    def __init__(
        self,
        *,
        model: str = "default",
        executable: str | None = None,
        timeout_seconds: float = 120.0,
        data_sharing_consent: bool = False,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        extra_args: tuple[str, ...] = (),
        price_table: PriceTable | None = None,
        cost_budget_cents: float | None = None,
    ) -> None:
        self.model = model
        self.executable = executable or os.environ.get(BIN_ENV_VAR, "opencode")
        self.timeout_seconds = float(timeout_seconds)
        self.data_sharing_consent = data_sharing_consent
        self.max_output_bytes = int(max_output_bytes)
        self.extra_args = tuple(extra_args)
        self.call_history: list[dict[str, Any]] = []
        # The CLI does not report token usage, so its cost is an estimate of
        # the completion size. The caps still apply: an estimate that is over
        # the cap is refused.
        self._ledger = BudgetLedger(
            price_table=price_table if price_table is not None else PriceTable(),
            max_cost_cents_per_run=cost_budget_cents,
        )

    # -- health ------------------------------------------------------------
    def version(self) -> str | None:
        """Return the installed CLI version, or ``None`` when it is absent."""
        try:
            result = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [self.executable, "--version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                shell=False,
                check=False,
                env=_CHILD_ENV(),
                cwd=str(SAFE_CWD),
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        return (result.stdout or result.stderr or "").strip().splitlines()[0][:200] or None

    def health_check(self) -> ProviderHealth:
        """Probe the installed CLI (``--version``) and report readiness.

        A missing binary, a failed ``--version``, or a withheld consent gate is
        reported as not-ok with the reason, never as silence.
        """
        if not self.data_sharing_consent:
            return ProviderHealth(
                ok=False,
                provider=self.name,
                model=self.model,
                detail="llm.data_sharing_consent is false; the CLI would not be run",
            )
        version = self.version()
        detail = version or f"the CLI at '{self.executable}' did not report a version"
        return ProviderHealth(
            ok=version is not None, provider=self.name, model=self.model, detail=detail
        )

    # -- invocation --------------------------------------------------------
    def _argv(self) -> list[str]:
        argv = [self.executable, "run", "--model", self.model, "--format", "json", *self.extra_args]
        return argv

    def _invoke(
        self, prompt: str, timeout: float, *, max_tokens: int
    ) -> tuple[dict[str, Any], str]:
        if not self.data_sharing_consent:
            raise PolicyViolationError(
                "The opencode provider runs an external CLI but llm.data_sharing_consent is "
                "false. No process was started. Review docs/llm.md, then set "
                "data_sharing_consent = true."
            )
        safe_prompt = redact_string(prompt)
        argv = self._argv()
        try:
            completed = subprocess.run(  # noqa: S603 - argv array, shell disabled
                argv,
                input=safe_prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                shell=False,
                check=False,
                env=_CHILD_ENV(),
                cwd=str(SAFE_CWD),
            )
        except FileNotFoundError as exc:
            raise ProviderUnavailableError(
                f"The opencode CLI was not found at '{self.executable}'. Install it or set "
                f"{BIN_ENV_VAR} to its path. No result was produced."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise BudgetExceededError(
                f"The opencode CLI exceeded its {timeout:.0f}s timeout and was terminated."
            ) from exc
        except OSError as exc:
            raise ProviderUnavailableError(f"Failed to start the opencode CLI: {exc}") from exc

        stdout = completed.stdout or ""
        stderr = completed.stderr or ""
        if completed.returncode != 0:
            lowered = stderr.lower()
            if "rate limit" in lowered or "429" in lowered:
                raise RateLimitError("The opencode CLI reported a rate limit.")
            raise ProviderUnavailableError(
                f"The opencode CLI exited with code {completed.returncode}: "
                f"{redact_string(stderr.strip())[:400]}"
            )
        # The previous revision silently truncated an oversized completion. A
        # truncated payload cannot be validated honestly, so it is rejected.
        check_output_budget(
            stdout,
            OutputBudget(max_bytes=self.max_output_bytes, max_tokens=max_tokens),
            field_path="opencode stdout",
        )
        return self._parse(stdout), stdout

    def _parse(self, stdout: str) -> dict[str, Any]:
        """Parse a JSON payload or OpenCode's newline-delimited JSON events."""
        text = stdout.strip()
        if not text:
            raise ProviderUnavailableError("The opencode CLI returned no output.")

        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None

        if parsed is not None:
            if not isinstance(parsed, dict):
                raise ProviderUnavailableError(
                    "The opencode CLI returned a JSON value that is not an object; it cannot be "
                    "validated against the requested schema."
                )
            if not self._is_json_event(parsed):
                return parsed
            events = [parsed]
        else:
            events = self._parse_json_event_lines(text)
            if events is None:
                # Retain compatibility with CLIs/wrappers that print a fenced or
                # prefixed JSON object instead of emitting OpenCode's event stream.
                parsed = self._parse_fenced(text)
                if not isinstance(parsed, dict):
                    raise ProviderUnavailableError(
                        "The opencode CLI returned a JSON value that is not an object; it cannot be "
                        "validated against the requested schema."
                    )
                return parsed

        text_parts: list[str] = []
        for event in events:
            part = event.get("part")
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                if event.get("type") == "text" or part.get("type") == "text":
                    text_parts.append(part["text"])
                    continue
            event_text = event.get("text")
            if event.get("type") == "text" and isinstance(event_text, str):
                text_parts.append(event_text)

        completion = "".join(text_parts).strip()
        if not completion:
            raise ProviderUnavailableError(
                "The opencode CLI returned JSON events but no text completion."
            )
        try:
            parsed_completion = json.loads(completion)
        except json.JSONDecodeError:
            parsed_completion = self._parse_fenced(completion)
        if not isinstance(parsed_completion, dict):
            raise ProviderUnavailableError(
                "The opencode CLI text completion was not a JSON object."
            )
        return parsed_completion

    @staticmethod
    def _is_json_event(value: dict[str, Any]) -> bool:
        """Identify a JSON event emitted by the OpenCode CLI."""
        event_type = value.get("type")
        return event_type in {"text", "step_start", "step_finish", "tool_use", "reasoning"} and (
            "part" in value or "sessionID" in value or "timestamp" in value
        )

    @classmethod
    def _parse_json_event_lines(cls, text: str) -> list[dict[str, Any]] | None:
        """Parse newline-delimited JSON objects, returning None for non-event text."""
        events: list[dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return None
            if not isinstance(event, dict):
                return None
            events.append(event)
        if events and all(cls._is_json_event(event) for event in events):
            return events
        return None

    @staticmethod
    def _parse_fenced(text: str) -> Any:
        """Recover a JSON object from a fenced or prefixed CLI response."""
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise ProviderUnavailableError(
                "The opencode CLI output was not valid JSON and contained no JSON object."
            )
        candidate = text[start : end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise ProviderUnavailableError(
                "The opencode CLI output was not valid JSON."
            ) from exc

    # -- provider protocol -------------------------------------------------
    def complete_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        max_tokens: int = 2048,
        timeout: int = 60,
    ) -> dict[str, Any]:
        """Return the raw JSON object the CLI produced, after contract checks."""
        parsed, _raw = self._invoke(prompt, float(timeout), max_tokens=max_tokens)
        return validate_provider_payload(parsed)

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        budget: BudgetConfig | None = None,
        policy: DataSharingPolicy | None = None,
    ) -> LLMResponse[T]:
        """Return a schema-validated response with usage and metadata."""
        if budget is None:
            budget = BudgetConfig()
        if policy is not None:
            policy.assert_provider_allowed(self.name)

        start = time.perf_counter()
        attempts = 0
        # Before the call: refuse it when its worst case already breaks a cap.
        self._ledger.preflight(
            model=self.model,
            estimated_prompt_tokens=estimate_tokens(prompt),
            max_completion_tokens=budget.max_tokens,
            max_cost_cents=budget.max_cost_cents,
        )
        while True:
            try:
                raw, stdout = self._invoke(
                    prompt, budget.timeout_seconds, max_tokens=budget.max_tokens
                )
                break
            except RateLimitError:
                # Bounded retry with backoff, matching the HTTP adapter. A
                # contract violation is deterministic and never retried.
                if attempts >= budget.max_retries:
                    raise
                time.sleep(min(budget.retry_backoff_factor * (2**attempts), 5.0))
                attempts += 1
        latency = time.perf_counter() - start

        parsed = validate_provider_output(raw, schema)
        # The CLI reports no token counts, so the usage is estimated from the
        # size of what it printed. The cost is charged from that estimate.
        estimated_tokens = max(1, len(stdout) // 4)
        usage = LLMUsage(
            prompt_tokens=estimated_tokens // 2,
            completion_tokens=estimated_tokens - estimated_tokens // 2,
            total_tokens=estimated_tokens,
            estimated_cost_cents=0.0,
        )
        usage.estimated_cost_cents = self._ledger.settle(
            model=self.model,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            max_cost_cents=budget.max_cost_cents,
        )
        metadata = LLMMetadata(
            provider=self.name,
            model=self.model,
            latency_seconds=latency,
            retries_attempted=attempts,
            fallback_used=False,
        )
        self.call_history.append({"prompt": prompt, "parsed": parsed, "usage": usage})
        return LLMResponse(parsed=parsed, raw_content=raw, usage=usage, metadata=metadata)


def build_opencode_provider(
    *,
    model: str,
    executable: str | None = None,
    timeout_seconds: float = 120.0,
    data_sharing_consent: bool = False,
    price_table: PriceTable | None = None,
    cost_budget_cents: float | None = None,
) -> OpenCodeCLIProvider:
    """Construct the provider, refusing to start when it is not configured."""
    if not model:
        raise ConfigurationError("llm.model must be set when provider = 'opencode'.")
    return OpenCodeCLIProvider(
        model=model,
        executable=executable,
        timeout_seconds=timeout_seconds,
        data_sharing_consent=data_sharing_consent,
        price_table=price_table,
        cost_budget_cents=cost_budget_cents,
    )


def opencode_auth_hint() -> str:
    """Human-readable hint shown when the CLI is missing."""
    return (
        "Install the OpenCode CLI and ensure it is on PATH, or set "
        f"{BIN_ENV_VAR} to its full path."
    )


__all__ = [
    "AuthenticationError",
    "OpenCodeCLIProvider",
    "build_opencode_provider",
    "opencode_auth_hint",
]
