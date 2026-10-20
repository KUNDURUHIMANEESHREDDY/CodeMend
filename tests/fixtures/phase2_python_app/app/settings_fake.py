"""Seeded secret-scanning defects: obviously-fake credentials.

These values are deliberate, well-known FakeAWS/FakeGitHub placeholders. They are
not live credentials, they belong to no account, and they exist only so the
detect-secrets adapter has a stable pattern to match. Never copy them anywhere.
"""

# Fake AWS access key: the AKIA prefix plus 16 characters of filler.
AWS_ACCESS_KEY_ID = "AKIAFAKEFAKEFAKEFAKE"

# Fake GitHub personal access token: ghp_ + 36 filler characters.
GITHUB_TOKEN = "ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE1234"


def describe() -> str:
    """Return a description that never contains a credential value."""
    return "fake credentials for scanner fixtures"
