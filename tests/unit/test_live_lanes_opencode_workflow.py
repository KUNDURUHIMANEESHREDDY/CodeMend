from pathlib import Path


def test_live_lanes_use_open_code_cli_without_http_provider_fallback() -> None:
    workflow = Path(".github/workflows/live-lanes.yml").read_text(encoding="utf-8")

    assert "Locate OpenCode CLI" in workflow
    assert "REPOFIX_OPENCODE_BIN" in workflow
    assert "Preflight - OpenCode CLI" in workflow
    assert "tests/unit/test_live_opencode_provider.py" in workflow
    assert "opencode/big-pickle" in workflow
    assert "AUTOFIX_LIVE_LLM_TESTS" in workflow
    assert "AUTOFIX_LLM_API_KEY" not in workflow
    assert "AUTOFIX_LLM_ENDPOINT" not in workflow
    assert "Direct OpenRouter fallback" not in workflow
    assert "openrouter/" not in workflow.lower()
