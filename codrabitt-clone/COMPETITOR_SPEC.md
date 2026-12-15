# CodeMend vs CodeRabbit — Competitor Positioning & Feature Spec

## 1. Vision

CodeMend is an AI-powered code review platform that competes with CodeRabbit. We provide automated PR/MR review, triage workflow, PR chat, and repo onboarding — with the same GitHub/GitLab integration but with better AI review quality, a more flexible triage board, and an open Python SDK for extensibility.

## 2. Current CodeMend Capabilities (baseline)

| Feature | Status | Notes |
|---------|--------|-------|
| Findings CRUD | ✅ | `/api/v1/findings` — create, list, get, update, delete findings |
| Verification runs | ✅ | `/api/v1/verify/runs` — start, track, finish verification runs |
| Triage items | ✅ | `/api/v1/triage` — list, move items between columns (in_review, approved, safe_to_close) |
| Repo configuration | ✅ | Repo model with repo_id, name, default_severity, auto_triage |
| AI review generation | ✅ | `/api/v1/reviews/generate` — Claude-powered structured reviews |
| Review storage | ✅ | Review model with review_id, pr_id, repo_id, summary, overall_severity, review_data JSON |
| PR commenting (GitHub) | ✅ | `/api/v1/gh-comments` — post comments to GitHub PRs |
| PR commenting (GitLab) | ✅ | `/api/v1/gl-comments` — post comments to GitLab MRs |
| GitHub webhooks | ✅ | `/api/v1/webhooks/github` — X-Hub-Signature-256 verification |
| GitLab webhooks | ✅ | `/api/v1/webhooks/gitlab` — X-Gitlab-Token verification |
| Auth (JWT + API key) | ✅ | Dual auth: Bearer JWT or X-API-Key, scope-based access control |
| React frontend | ⚠️ | Scaffold only — Vite + React 18, AuthContext, Login/Dashboard/Nav components |
| Docker + K8s | ✅ | Dockerfile, docker-compose.yml, k8s manifests |
| Python SDK | ✅ | `codrabitt-sdk` — CodrabittClient covering all API endpoints |
| Analytics | ✅ | `/api/v1/analytics/overview` and `/api/v1/analytics/trends` |

## 3. CodeRabbit Features We Need to Match/Beat

| CodeRabbit Feature | CodeMend Status | Gap | Priority |
|--------------------|-----------------|-----|----------|
| AI PR review with line-level comments | ✅ | Basic; needs better context awareness | High |
| PR/MR chat interface | ❌ | Not implemented | High |
| Repo onboarding flow | ❌ | Not implemented | High |
| Triage board UI | ⚠️ | Backend only; no frontend | High |
| GitHub/GitLab OAuth app install | ❌ | Webhooks exist but no OAuth flow | Medium |
| Webhook secret management UI | ❌ | Backend only | Medium |
| Fix suggestions / code suggestions | ⚠️ | Claude suggestions exist but not applied via UI | Medium |
| Severity scoring | ✅ | Low/medium/high/blocker; needs refinement | Medium |
| Review workflow (approve/request-changes) | ⚠️ | Triage columns exist; no approve/reject states | Medium |
| Batch review generation | ✅ | `/api/v1/reviews/batch` | Low |

## 4. Differentiation Strategy (CodeMend's Edge)

1. **Open Python SDK** — CodeRabbit is a closed SaaS; CodeMend ships `codrabitt-sdk` for programmatic access and self-hosting.
2. **Self-hostable** — Docker + K8s + SQLite/PostgreSQL; run on your own infra, no vendor lock-in.
3. **Flexible triage** — Customizable triage columns and auto-triage rules per repo.
4. **Batch + streaming reviews** — Generate reviews for multiple PRs at once via `/api/v1/reviews/batch`.
5. **No per-PR pricing** — Self-hosted means no per-repository or per-PR seat fees.

## 5. Feature Spec — What to Build (Tasks t5–t10)

### t5: Competitor positioning & feature spec (this document)
**Deliverable:** `COMPETITOR_SPEC.md` — this file.

### t6: Enhanced AI review engine
**Goal:** Improve AI-powered findings generation with better code context awareness, severity scoring, and fix suggestions.
**Changes:**
- Enhance `ai_review.py` system prompt to include code context (surrounding lines, related files)
- Add severity scoring refinement (confidence score per finding)
- Add code suggestion field (actual replacement code snippet)
- Add finding categories (bug, security, performance, style, documentation)
- Integrate with existing `/api/v1/reviews/generate` and `/api/v1/reviews/batch`

**Files:** `app/ai_review.py`, `app/main.py`

### t7: PR chat interface
**Goal:** Build a chat interface letting users ask the AI about code changes in a PR/MR, with threaded conversation and code references.
**Changes:**
- New endpoint: `POST /api/v1/chat/pr` — ask a question about a specific PR
- New endpoint: `GET /api/v1/chat/pr/{pr_id}/history` — get conversation history
- Store chat messages in a new `ChatMessage` model
- Frontend: chat panel in the PR review view
- Reference specific findings/lines in chat responses

**Files:** `app/main.py`, `app/models.py`, `frontend/src/` (new chat component)

### t8: Enhanced frontend dashboard — repo onboarding, triage, review workflow
**Goal:** Upgrade the React dashboard with repo onboarding flow, triage board, and review workflow UI.
**Changes:**
- Repo onboarding: connect GitHub/GitLab repo, configure webhook, set default severity
- Triage board: Kanban-style board with columns (in_review → approved → safe_to_close → dismissed)
- Review workflow: approve, request changes, dismiss findings
- PR list view with review status badges
- Findings detail view with fix suggestions

**Files:** `frontend/src/` (new components: RepoOnboarding, TriageBoard, ReviewWorkflow, PRList)

### t9: GitHub/GitLab app integration — OAuth & webhook secrets
**Goal:** Add OAuth app installation flow, webhook secret management, and secure credential storage for GitHub and GitLab connections.
**Changes:**
- New endpoint: `GET/POST /api/v1/integrations/github/oauth` — GitHub OAuth flow
- New endpoint: `GET/POST /api/v1/integrations/gitlab/oauth` — GitLab OAuth flow
- New endpoint: `GET/POST /api/v1/integrations/webhook-secrets` — manage webhook secrets per repo
- Store integration credentials (encrypted at rest)
- Auto-configure webhooks on repo connect

**Files:** `app/main.py`, `app/models.py` (new Integration model)

### t10: Production deployment — Docker, k8s, CI/CD
**Goal:** Add production-ready Docker, Kubernetes, and CI/CD pipeline configs.
**Changes:**
- Multi-stage Dockerfile with production and dev targets
- docker-compose with postgres + redis + api + frontend
- K8s: deployment, service, configmap, secret, ingress, HPA
- GitHub Actions CI: lint, test, build, deploy
- Health check endpoint improvements
- Rate limiting middleware

**Files:** `Dockerfile`, `docker-compose.yml`, `k8s/`, `.github/workflows/`, `app/main.py` (rate limiting)

## 6. Success Criteria

- [ ] t5: `COMPETITOR_SPEC.md` reviewed and approved
- [ ] t6: Enhanced AI review engine produces reviews with code suggestions and severity confidence
- [ ] t7: PR chat endpoint returns contextual answers referencing specific findings
- [ ] t8: Frontend dashboard shows repo onboarding, triage board, and review workflow
- [ ] t9: OAuth + webhook secret management endpoints functional
- [ ] t10: Production Docker/K8s/CI configs deployable

## 7. Files to Create/Modify

### New files:
- `COMPETITOR_SPEC.md` (this document)
- `app/models.py` — add `ChatMessage`, `Integration` models (extend existing)
- `frontend/src/components/RepoOnboarding.jsx`
- `frontend/src/components/TriageBoard.jsx`
- `frontend/src/components/ReviewWorkflow.jsx`
- `frontend/src/components/ChatPanel.jsx`
- `frontend/src/components/PRList.jsx`
- `.github/workflows/ci.yml`
- `.env.example` (update with new vars)

### Modified files:
- `app/ai_review.py` — enhanced system prompt, severity scoring, code suggestions
- `app/main.py` — new endpoints: chat, OAuth, webhook secrets, rate limiting
- `frontend/App.jsx` or `frontend/src/main.jsx` — wire up new components
- `docker-compose.yml` — add redis, frontend service
- `k8s/` — add ingress, HPA, update existing manifests
