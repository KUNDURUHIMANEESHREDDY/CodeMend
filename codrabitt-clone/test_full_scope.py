import sys
sys.path.insert(0, r'.')
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

from app import auth
from app.database import init_db
import asyncio

# Initialize database tables
asyncio.run(init_db())

test_key = asyncio.run(auth.generate_api_key('test-user', ['read:findings', 'write:findings']))

print('=== Testing Multi-Repo + Full Scope Endpoints ===')
print()

# Test 1: List repos (should be empty initially)
print('=== Test 1: List Repos ===')
resp = client.get('/api/v1/repos', headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()}')
print()

# Test 2: Create a repo
print('=== Test 2: Create Repo ===')
resp = client.post('/api/v1/repos', json={
    'repo_id': 'test-repo',
    'name': 'Test Repository',
    'description': 'A test repository'
}, headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()}')
print()

# Test 3: List findings for the repo
print('=== Test 3: List Findings ===')
resp = client.get('/api/v1/findings?repoId=test-repo', headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
if resp.status_code == 200:
    body = resp.json()
    print(f'Found {len(body)} findings')
    if body:
        print(f'First finding: {body[0].get("title", "unnamed")}')
else:
    print(f'Error: {resp.json()}')
print()

# Test 4: List reviews
print('=== Test 4: List Reviews ===')
resp = client.get('/api/v1/reviews?repoId=test-repo', headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()}')
print()

# Test 5: Analytics overview
print('=== Test 5: Analytics Overview ===')
resp = client.get('/api/v1/analytics/overview?repoId=test-repo', headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()}')
print()

# Test 6: Analytics trends
print('=== Test 6: Analytics Trends ===')
resp = client.get('/api/v1/analytics/trends?repoId=test-repo&days=7', headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()}')
print()

# Test 7: Post GitHub comment
print('=== Test 7: Post GitHub Comment ===')
resp = client.post('/api/v1/gh-comments', json={
    'pr_id': 'pr/123',
    'repo_id': 'test-repo',
    'comment_body': 'This is a test review comment from CodeRabbit!'
}, headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()}')
print()

# Test 8: Post GitLab comment
print('=== Test 8: Post GitLab Comment ===')
resp = client.post('/api/v1/gl-comments', json={
    'pr_id': 'pr/123',
    'repo_id': 'test-repo',
    'comment_body': 'This is a test GitLab comment from CodeRabbit!'
}, headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()}')
print()

# Test 9: List triage items
print('=== Test 9: List Triage ===')
resp = client.get('/api/v1/triage?prId=pr/123', headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()[:2] if resp.status_code == 200 else resp.json()}')
print()

# Test 10: Update triage item
print('=== Test 10: Update Triage ===')
resp = client.patch('/api/v1/triage', json={
    'triage_item_id': 'test-item-1',
    'column': 'in_review'
}, headers={'X-API-Key': test_key})
print(f'Status: {resp.status_code}')
print(f'Body: {resp.json()}')
print()

print('All multi-repo/full-scope tests completed!')