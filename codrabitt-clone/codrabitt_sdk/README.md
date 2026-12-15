# codrabitt-sdk

Python client SDK for the CodeRabbit API Clone (codrabitt-clone).

## Installation

```bash
pip install codrabitt-sdk
```

Or install from source:

```bash
pip install -e .
```

## Usage

```python
from codrabitt_sdk import CodrabittClient

# Initialize client
client = CodrabittClient(base_url="http://127.0.0.1:8000")

# Health check
health = client.health()
print(health)

# Authenticate with API key
client.login(api_key="your-api-key")

# Or set JWT token directly
client.jwt_token = "your-jwt-token"

# List repositories
repos = client.list_repos()

# List findings
findings = client.list_findings(repo_id="my-repo")

# Create an API key
client.create_api_key(key_id="my-key", scopes=["read:findings", "write:triage"])

# Post a comment to a GitHub PR
client.post_github_comment(
    pr_id="123",
    repo_id="my-repo",
    comment_body="Great work on this PR!"
)

# Close the client when done
client.close()

# Or use as a context manager
with CodrabittClient() as client:
    print(client.health())
```

## Authentication

The SDK supports two authentication methods:

1. **X-API-Key**: Pass `api_key` to the constructor or call `login(api_key=...)` to exchange for a JWT token.
2. **JWT Bearer**: Set `jwt_token` directly or obtain it via `login()`.

## API Coverage

- Health: `health()`
- Auth: `login()`, `refresh_token()`, `list_api_keys()`, `create_api_key()`, `delete_api_key()`
- Repositories: `list_repos()`, `create_repo()`
- Findings: `list_findings()`, `create_finding()`, `get_finding()`, `update_finding()`, `delete_finding()`
- Verification Runs: `list_verification_runs()`, `start_verification_run()`, `get_verification_run()`, `finish_verification_run()`
- Triage: `list_triage()`, `update_triage()`
- Reviews: `list_reviews()`, `get_review()`, `generate_review()`, `batch_generate_reviews()`
- PR Commenting: `post_github_comment()`, `post_gitlab_comment()`
- Webhooks: `github_webhook()`, `gitlab_webhook()`
- Analytics: `analytics_overview()`, `analytics_trends()`

## Typed Responses

Pydantic models are available for typed responses:

```python
from codrabitt_sdk import Finding, ReviewResult
```

## License

MIT