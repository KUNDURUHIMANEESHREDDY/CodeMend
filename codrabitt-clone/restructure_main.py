import re

with open('C:/Users/himan/Downloads/CodeMend-main/codrabitt-clone/app/main.py', 'r') as f:
    lines = f.readlines()

# Find all section header lines (0-indexed)
section_indices = {}
for i, line in enumerate(lines):
    stripped = line.strip()
    if 'Findings Endpoints' in stripped:
        section_indices['findings_start'] = i
    elif 'Verification Endpoints' in stripped:
        section_indices['verification_start'] = i
    elif 'Triage Endpoints' in stripped:
        section_indices['triage_start'] = i
    elif 'Repository Configuration Endpoints' in stripped:
        section_indices['repo_config_start'] = i
    elif 'AI Review Endpoints' in stripped and 'ai_review_1' not in section_indices:
        section_indices['ai_review_1'] = i
    elif 'AI Review Endpoints' in stripped:
        section_indices['ai_review_2'] = i
    elif 'GitHub/GitLab PR Commenting Endpoints' in stripped:
        section_indices['comments_start'] = i
    elif 'Analytics Endpoints' in stripped:
        section_indices['analytics_start'] = i
    elif 'Webhook Handlers' in stripped:
        section_indices['webhooks_start'] = i
    elif 'Auth Flow Endpoints' in stripped:
        section_indices['auth_start'] = i
    elif 'PR Chat Endpoints' in stripped:
        section_indices['chat_start'] = i
    elif 'OAuth Endpoints' in stripped:
        section_indices['oauth_start'] = i
    elif 'Webhook Secrets Endpoints' in stripped:
        section_indices['webhook_secrets_start'] = i

# Find where each section ends (start of next section or /health)
all_starts = sorted(section_indices.values())
print("All section starts:", {k: v+1 for k, v in section_indices.items()})

# Determine end of each section
# A section ends at the start of the next section, or at /health
sorted_sections = sorted(section_indices.items(), key=lambda x: x[1])
for idx, (name, start) in enumerate(sorted_sections):
    if idx + 1 < len(sorted_sections):
        end = sorted_sections[idx + 1][1]
    else:
        end = len(lines)
    print(f"  {name}: lines {start+1} to {end}")

# Now build the list of lines to keep
# Keep:
# - Lines 0-58 (imports through get_db_dep)
# - /health endpoint (find its start and end)
# - post_github_commit_status and post_gitlab_commit_status helpers
# - Everything after webhook_secrets section (oauth token at end) - but this is now in oauth.py

# Find /health endpoint
health_start = None
health_end = None
for i, line in enumerate(lines):
    if '@app.get("/health")' in line:
        health_start = i
    if health_start is not None and i > health_start:
        if line.strip() == '' and i > health_start + 5:
            # Look for end of function
            pass

# Let me find the health function end by looking for next @app or section header
health_func_end = None
if health_start:
    for i in range(health_start + 1, len(lines)):
        if lines[i].startswith('@app.') or '# =====' in lines[i]:
            health_func_end = i
            break
    if health_func_end is None:
        health_func_end = len(lines)

print(f"\n/health endpoint: lines {health_start+1} to {health_func_end}")

# Find post_github_commit_status and post_gitlab_commit_status
helpers_start = None
helpers_end = None
for i, line in enumerate(lines):
    if 'async def post_github_commit_status' in line:
        helpers_start = i
    if helpers_start and 'async def post_gitlab_commit_status' in line:
        pass
    if helpers_start and i > helpers_start + 10:
        if '# =====' in line:
            helpers_end = i
            break

print(f"Helpers: lines {helpers_start+1} to {helpers_end}")

# Build new content:
# Part 1: Lines 0-58 (imports through get_db_dep, line 58 is index 57)
# Part 2: Router imports
# Part 3: Router include_router calls
# Part 4: /health endpoint
# Part 5: Helper functions (post_github_commit_status, post_gitlab_commit_status)

keep_lines = lines[0:58]  # indices 0-57

# Add router imports
router_imports = '''
from .routers import findings, verification, triage, repos, reviews, comments, analytics, auth, oauth, chat, webhook_secrets, webhooks

'''
keep_lines.append(router_imports)

# Add include_router calls
include_routers = '''
# Include all route routers
app.include_router(findings.router)
app.include_router(verification.router)
app.include_router(triage.router)
app.include_router(repos.router)
app.include_router(reviews.router)
app.include_router(comments.router)
app.include_router(analytics.router)
app.include_router(auth.router)
app.include_router(oauth.router)
app.include_router(chat.router)
app.include_router(webhook_secrets.router)
app.include_router(webhooks.router)

'''
keep_lines.append(include_routers)

# Add /health endpoint
if health_start and health_func_end:
    keep_lines.extend(lines[health_start:health_func_end])

# Add helper functions
if helpers_start and helpers_end:
    keep_lines.extend(lines[helpers_start:helpers_end])

# Write new main.py
new_content = ''.join(keep_lines)
with open('C:/Users/himan/Downloads/CodeMend-main/codrabitt-clone/app/main.py', 'w') as f:
    f.write(new_content)

print(f"\nNew main.py: {len(new_content)} chars, {len(keep_lines)} lines")
