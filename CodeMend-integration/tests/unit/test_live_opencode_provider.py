"""Opt-in integration check for the official OpenCode CLI free-model path.

This deliberately exercises OpenCode from its own CLI. It does not route
OpenCode free-tier traffic through an unrelated OpenAI-compatible gateway.
The CLI reports no vendor token counts, so the provider validates structure
and records its documented conservative usage estimate instead.
"""

from __future__ import annotations

import os

import pytest
from pydantic import BaseModel

from autofix_os.llm.llm import BudgetConfig
from autofix_os.llm.opencode import OpenCodeCLIProvider


class _LivePayload(BaseModel):
    ok: bool


@pytest.mark.skipif(
    os.environ.get("AUTOFIX_LIVE_LLM_TESTS") != "1",
    reason="set AUTOFIX_LIVE_LLM_TESTS=1 to execute a real OpenCode CLI call",
)
def test_live_opencode_free_model_returns_validated_structured_output() -> None:
    model = os.environ.get("AUTOFIX_LLM_MODEL") or "opencode/big-pickle"
    provider = OpenCodeCLIProvider(
        model=model,
        data_sharing_consent=True,
    )
    budget = BudgetConfig(
        max_tokens=512,
        timeout_seconds=90,
        max_cost_cents=100.0,
    )

    response = provider.generate_structured(
        'Return only the JSON object {"ok": true}. Do not include markdown.',
        _LivePayload,
        budget=budget,
    )

    assert response.parsed.ok is True
    assert response.usage.total_tokens > 0
    assert response.metadata.provider == "opencode"
    assert response.metadata.model == model
    assert response.metadata.fallback_used is False
    assert provider.total_cost_cents == pytest.approx(response.usage.estimated_cost_cents)
