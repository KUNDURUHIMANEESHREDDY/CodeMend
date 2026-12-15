import re

with open('C:/Users/himan/Downloads/CodeMend-main/codrabitt-clone/app/main.py', 'r') as f:
    content = f.read()

lines = content.split('\n')

# Find line numbers for section boundaries
section_starts = {}
for i, line in enumerate(lines):
    if 'Findings Endpoints' in line:
        section_starts['findings'] = i
    elif 'Verification Endpoints' in line:
        section_starts['verification'] = i
    elif 'Triage Endpoints' in line:
        section_starts['triage'] = i
    elif 'Repository Configuration Endpoints' in line:
        section_starts['repo_config'] = i
    elif 'AI Review Endpoints' in line and 'ai_review_first' not in section_starts:
        section_starts['ai_review_first'] = i
    elif 'AI Review Endpoints' in line:
        section_starts['ai_review_second'] = i
    elif 'GitHub/GitLab PR Commenting Endpoints' in line:
        section_starts['comments'] = i
    elif 'Analytics Endpoints' in line:
        section_starts['analytics'] = i
    elif 'Webhook Handlers' in line:
        section_starts['webhooks'] = i
    elif 'Auth Flow Endpoints' in line:
        section_starts['auth'] = i
    elif 'PR Chat Endpoints' in line:
        section_starts['chat'] = i
    elif 'OAuth Endpoints' in line:
        section_starts['oauth'] = i
    elif 'Webhook Secrets Endpoints' in line:
        section_starts['webhook_secrets'] = i

print("Section line numbers (0-indexed):")
for k, v in sorted(section_starts.items(), key=lambda x: x[1]):
    print(f"  {k}: line {v+1}")
