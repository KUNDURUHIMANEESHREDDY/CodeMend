import sys
sys.path.insert(0, r'.')
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

# Test 1: AI Health Check (without Claude API key - should return configured_missing)
print("=== Test 1: AI Health Check (no API key) ===")
resp = client.get("/api/v1/reviews/health")
print(f"Status: {resp.status_code}")
print(f"Body: {resp.json()}")
print()

# Test 2: Generate review endpoint (requires auth, will fail without Claude key)
print("=== Test 2: Generate Review (no auth) ===")
resp = client.post(
    "/api/v1/reviews/generate",
    json={
        "findings": [
            {
                "analysis_run_id": "test-1",
                "repo_id": "test-repo",
                "path": "src/index.js",
                "severity": "high",
                "title": "Missing error handling",
                "description": "No error handling around file operations",
                "start_line": 10,
                "end_line": 10,
                "commit_sha": "abc123",
                "framework": "javascript",
                "category": "error-handling",
            }
        ],
        "pr_id": "pr-123",
        "repo_id": "test-repo",
    },
)
print(f"Status: {resp.status_code}")
print(f"Body: {resp.json()}")
print()

# Test 3: Batch endpoint (requires proper structure)
print("=== Test 3: Batch Generate Reviews ===")
resp = client.post(
    "/api/v1/reviews/batch",
    json={
        "requests": [
            {
                "findings": [
                    {
                        "analysis_run_id": "test-1",
                        "repo_id": "test-repo",
                        "path": "src/index.js",
                        "severity": "high",
                        "title": "Missing error handling",
                        "description": "No error handling around file operations",
                        "start_line": 10,
                        "end_line": 10,
                        "commit_sha": "abc123",
                        "framework": "javascript",
                        "category": "error-handling",
                    }
                ],
                "pr_id": "pr-123",
                "repo_id": "test-repo",
            }
        ]
    },
)
print(f"Status: {resp.status_code}")
print(f"Body: {resp.json()}")
print()

# Test 4: Generate review with auth header (no Claude key - should return fallback)
print("=== Test 4: Generate Review (with auth, no Claude key) ===")
resp = client.post(
    "/api/v1/reviews/generate",
    json={
        "findings": [
            {
                "analysis_run_id": "test-1",
                "repo_id": "test-repo",
                "path": "src/index.js",
                "severity": "high",
                "title": "Missing error handling",
                "description": "No error handling around file operations",
                "start_line": 10,
                "end_line": 10,
                "commit_sha": "abc123",
                "framework": "javascript",
                "category": "error-handling",
            }
        ],
        "pr_id": "pr-123",
        "repo_id": "test-repo",
    },
    headers={"X-API-Key": "test-key"},  # This will auth but Claude key is missing
)
print(f"Status: {resp.status_code}")
print(f"Body: {resp.json()}")
print()

print("All tests completed!")