from pathlib import Path

WORKFLOW = Path(".github/workflows/live-lanes.yml")


def test_live_contract_and_llm_provider_have_separate_permission_scopes() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    github_contract, llm_provider = workflow.split("  llm-provider:", maxsplit=1)
    provider_header = llm_provider.split("    steps:", maxsplit=1)[0]

    assert "  github-contract:" in github_contract
    assert "    permissions:\n      contents: write\n      pull-requests: write" in github_contract
    assert "    permissions:\n      contents: read" in provider_header
    assert "needs:" not in provider_header


def test_local_router_failure_is_reported_without_masking_a_valid_fallback() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "Add-Content -Path $env:GITHUB_OUTPUT -Value ('result=' + $preflightResult)" in workflow
    assert "steps.llm_preflight.outputs.result == 'failure'" in workflow
    assert "steps.llm_direct_fallback.outcome == 'success'" in workflow


def test_real_provider_call_requires_a_verified_route_or_fallback() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "steps.llm_preflight.outputs.result == 'success' || steps.llm_direct_fallback.outcome == 'success'" in workflow
    assert "direct fallback refused: the configured endpoint is not loopback" in workflow
    assert "no credential was printed or forwarded" in workflow

def test_github_cli_token_file_is_removed_even_when_contract_fails() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    github_contract = workflow.split("  llm-provider:", maxsplit=1)[0]
    cleanup = github_contract.split("- name: Remove temporary GitHub CLI credentials", maxsplit=1)

    assert len(cleanup) == 2, "the self-hosted job must clean its persisted token file"
    cleanup_step = cleanup[1].split("    steps:", maxsplit=1)[0]
    assert "if: always()" in cleanup_step
    assert "Remove-Item -LiteralPath $env:GH_CONFIG_DIR -Recurse -Force" in cleanup_step
