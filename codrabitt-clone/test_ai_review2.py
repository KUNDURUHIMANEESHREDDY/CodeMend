import sys
sys.path.insert(0, r'.')
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

# Generate a test API key via the auth module
import asyncio
from app import auth
from app.database import init_db

# Initialize database tables
asyncio.run(init_db())

test_key = asyncio.run(auth.generate_api_key('test-key-1', ['read:findings', 'write:findings']))

print("=== Test 1: AI Health Check (no API key) ===")
resp = client.get("/api/v1/reviews/health")
print(f"Status: {resp.status_code}")
print(f"Body: {resp.json()}")
print()

print("=== Test 2: Generate Review (with API key auth) ===")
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
    headers={"X-API-Key": test_key},
)
print(f"Status: {resp.status_code}")
if resp.status_code == 500:
    print(f"Error (expected without Claude key): {resp.json()}")
else:
    print(f"Body: {resp.json()}")
print()

print("=== Test 3: Batch Generate Reviews (with API key) ===")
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
    headers={"X-API-Key": test_key},
)
print(f"Status: {resp.status_code}")
if resp.status_code == 500:
    print(f"Error (expected without Claude key): {resp.json()}")
else:
    print(f"Body: {resp.json()}")
print()

print("All tests completed!")