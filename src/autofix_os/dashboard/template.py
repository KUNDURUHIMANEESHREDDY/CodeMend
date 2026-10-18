"""Dashboard HTML template and UI rendering."""

from __future__ import annotations


def get_dashboard_html() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AutoFix OS — Autonomous Codebase Analysis & Repair</title>
    <style>
        :root {
            --bg: #0f172a;
            --surface: #1e293b;
            --surface-hover: #334155;
            --border: #334155;
            --text: #f8fafc;
            --text-muted: #94a3b8;
            --primary: #3b82f6;
            --primary-hover: #2563eb;
            --success: #10b981;
            --warning: #f59e0b;
            --danger: #ef4444;
            --critical: #dc2626;
            --info: #06b6d4;
            --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background: var(--bg);
            color: var(--text);
            line-height: 1.5;
            padding: 0;
        }
        header {
            background: var(--surface);
            border-bottom: 1px solid var(--border);
            padding: 1rem 2rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .logo { font-size: 1.25rem; font-weight: 700; color: #fff; display: flex; align-items: center; gap: 0.5rem; }
        .logo span { color: var(--primary); }
        .badge {
            display: inline-block;
            padding: 0.2rem 0.6rem;
            border-radius: 9999px;
            font-size: 0.75rem;
            font-weight: 600;
            text-transform: uppercase;
        }
        .badge-critical { background: #7f1d1d; color: #fca5a5; }
        .badge-high { background: #831843; color: #fbcfe8; }
        .badge-medium { background: #78350f; color: #fde68a; }
        .badge-low { background: #064e3b; color: #a7f3d0; }
        .badge-info { background: #164e63; color: #a5f3fc; }
        .badge-success { background: #065f46; color: #6ee7b7; }
        .badge-completed { background: #065f46; color: #6ee7b7; }
        .badge-running { background: #1e3a8a; color: #93c5fd; }
        .badge-failed { background: #7f1d1d; color: #fca5a5; }
        .badge-not-installed { background: #374151; color: #9ca3af; }

        .container {
            max-width: 1400px;
            margin: 0 auto;
            padding: 2rem;
            display: grid;
            grid-template-columns: 350px 1fr;
            gap: 2rem;
        }
        @media (max-width: 900px) { .container { grid-template-columns: 1fr; } }

        .panel {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 1.5rem;
            margin-bottom: 1.5rem;
        }
        .panel h2 { font-size: 1.1rem; margin-bottom: 1rem; color: #fff; border-bottom: 1px solid var(--border); padding-bottom: 0.5rem; }

        label { display: block; font-size: 0.85rem; color: var(--text-muted); margin-bottom: 0.3rem; }
        input, select {
            width: 100%;
            background: #0f172a;
            border: 1px solid var(--border);
            color: #fff;
            padding: 0.6rem;
            border-radius: 6px;
            margin-bottom: 0.8rem;
            font-size: 0.9rem;
        }
        button {
            background: var(--primary);
            color: #fff;
            border: none;
            padding: 0.6rem 1.2rem;
            border-radius: 6px;
            font-weight: 600;
            cursor: pointer;
            transition: background 0.2s;
        }
        button:hover { background: var(--primary-hover); }
        button.secondary { background: var(--surface-hover); }
        button.secondary:hover { background: #475569; }

        .repo-card {
            background: #0f172a;
            border: 1px solid var(--border);
            border-radius: 6px;
            padding: 0.8rem;
            margin-bottom: 0.8rem;
            cursor: pointer;
            transition: border-color 0.2s;
        }
        .repo-card.active { border-color: var(--primary); }
        .repo-card:hover { border-color: var(--text-muted); }
        .repo-title { font-weight: 600; font-size: 0.95rem; }
        .repo-meta { font-size: 0.8rem; color: var(--text-muted); }

        table { width: 100%; border-collapse: collapse; margin-top: 1rem; font-size: 0.9rem; }
        th, td { text-align: left; padding: 0.75rem; border-bottom: 1px solid var(--border); }
        th { color: var(--text-muted); font-size: 0.8rem; text-transform: uppercase; }
        tr:hover { background: var(--surface-hover); cursor: pointer; }

        .diff-box {
            background: #0f172a;
            padding: 1rem;
            border-radius: 6px;
            font-family: var(--font-mono);
            font-size: 0.85rem;
            overflow-x: auto;
            white-space: pre-wrap;
            border: 1px solid var(--border);
        }
        .json-pre {
            background: #0f172a;
            padding: 0.8rem;
            border-radius: 6px;
            font-family: var(--font-mono);
            font-size: 0.8rem;
            max-height: 250px;
            overflow-y: auto;
        }
        .filter-bar { display: flex; gap: 0.8rem; align-items: center; margin-bottom: 1rem; flex-wrap: wrap; }
        .filter-bar select { width: auto; margin-bottom: 0; }
        .hidden { display: none; }
    </style>
</head>
<body>
    <header>
        <div class="logo">
            AutoFix <span>OS</span> <small style="font-size: 0.75rem; color: var(--text-muted); font-weight: normal;">Phase 1-3 Control Plane</small>
        </div>
        <div style="display: flex; gap: 1rem; align-items: center;">
            <span id="active-repo-badge" class="badge badge-info">No Repo Selected</span>
            <span class="badge badge-success">API Online</span>
        </div>
    </header>

    <div class="container">
        <!-- Sidebar: Repositories -->
        <aside>
            <div class="panel">
                <h2>Register Local Repository</h2>
                <form id="register-repo-form">
                    <label for="repo-path">Repository Path</label>
                    <input type="text" id="repo-path" placeholder="C:\\path\\to\\project or /path/to/project" required>

                    <label for="repo-name">Display Name (Optional)</label>
                    <input type="text" id="repo-name" placeholder="my-service">

                    <button type="submit" style="width: 100%;">Register Repository</button>
                </form>
            </div>

            <div class="panel">
                <h2>Repositories (<span id="repo-count">0</span>)</h2>
                <div id="repo-list">Loading repositories...</div>
            </div>
        </aside>

        <!-- Main Workspace -->
        <main>
            <!-- Scan & Metadata Bar -->
            <div id="repo-details-panel" class="panel hidden">
                <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 1rem;">
                    <div>
                        <h2 id="current-repo-name" style="margin-bottom: 0.2rem; border-bottom: none;">Repository Name</h2>
                        <div id="current-repo-path" style="font-size: 0.85rem; color: var(--text-muted); font-family: var(--font-mono);"></div>
                    </div>
                    <div>
                        <button id="btn-start-scan">Start Scan</button>
                    </div>
                </div>

                <div id="discovery-summary" style="font-size: 0.85rem; color: var(--text-muted); margin-bottom: 1rem;"></div>

                <div id="latest-scan-info" style="margin-top: 1rem; padding-top: 1rem; border-top: 1px solid var(--border);">
                    <h3>Latest Scan & Scanners</h3>
                    <div id="scanner-executions-list" style="margin-top: 0.5rem;">No scans recorded yet.</div>
                </div>
            </div>

            <!-- Findings Section -->
            <div id="findings-panel" class="panel hidden">
                <h2>Codebase Findings</h2>
                <div class="filter-bar">
                    <label>Severity:</label>
                    <select id="filter-severity">
                        <option value="">All Severities</option>
                        <option value="critical">Critical</option>
                        <option value="high">High</option>
                        <option value="medium">Medium</option>
                        <option value="low">Low</option>
                        <option value="info">Info</option>
                    </select>

                    <label>Status:</label>
                    <select id="filter-status">
                        <option value="">All Statuses</option>
                        <option value="discovered">Discovered</option>
                        <option value="in-repair">In Repair</option>
                        <option value="verified">Verified</option>
                        <option value="false_positive">False Positive</option>
                    </select>

                    <span style="margin-left: auto; font-size: 0.85rem; color: var(--text-muted);">
                        Found: <strong id="findings-count" style="color: #fff;">0</strong>
                    </span>
                </div>

                <table id="findings-table">
                    <thead>
                        <tr>
                            <th>Severity</th>
                            <th>Rule ID</th>
                            <th>Title</th>
                            <th>Location</th>
                            <th>Scanner</th>
                            <th>Status</th>
                        </tr>
                    </thead>
                    <tbody id="findings-tbody">
                        <tr><td colspan="6" style="text-align: center; color: var(--text-muted);">No findings loaded.</td></tr>
                    </tbody>
                </table>
            </div>

            <!-- Finding Detail & Traceability Modal/View -->
            <div id="finding-detail-panel" class="panel hidden">
                <h2>Finding Traceability & Repair</h2>
                <div id="finding-detail-content"></div>
                <div style="margin-top: 1rem; display: flex; gap: 0.8rem;">
                    <button id="btn-create-repair">Request Repair Task</button>
                    <button id="btn-close-detail" class="secondary">Close</button>
                </div>
            </div>

            <!-- Audit History Section -->
            <div id="audit-panel" class="panel hidden">
                <h2>Repository Audit Trail</h2>
                <table id="audit-table">
                    <thead>
                        <tr>
                            <th>Timestamp</th>
                            <th>Event Type</th>
                            <th>Actor</th>
                            <th>Details</th>
                        </tr>
                    </thead>
                    <tbody id="audit-tbody">
                        <tr><td colspan="4" style="text-align: center; color: var(--text-muted);">No audit events.</td></tr>
                    </tbody>
                </table>
            </div>
        </main>
    </div>

    <script>
        let selectedRepoId = null;
        let selectedFindingId = null;
        let currentFindings = [];

        async function fetchAPI(url, options = {}) {
            try {
                const res = await fetch(url, options);
                if (!res.ok) {
                    const err = await res.json().catch(() => ({ detail: res.statusText }));
                    throw new Error(err.detail || 'API request failed');
                }
                return await res.json();
            } catch (err) {
                console.error(err);
                alert(err.message);
                throw err;
            }
        }

        async function loadRepositories() {
            try {
                const repos = await fetchAPI('/repositories');
                const list = document.getElementById('repo-list');
                document.getElementById('repo-count').textContent = repos.length;
                if (repos.length === 0) {
                    list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem;">No repositories registered.</p>';
                    return;
                }
                list.innerHTML = repos.map(r => `
                    <div class="repo-card ${r.id === selectedRepoId ? 'active' : ''}" onclick="selectRepository('${r.id}')">
                        <div class="repo-title">${r.display_name}</div>
                        <div class="repo-meta">${r.canonical_location}</div>
                        <div class="repo-meta" style="margin-top: 0.3rem;">
                            <span class="badge badge-info">${r.provider}</span>
                            ${r.default_branch ? `<span class="badge" style="background: #334155;">${r.default_branch}</span>` : ''}
                        </div>
                    </div>
                `).join('');
            } catch (e) {
                document.getElementById('repo-list').innerHTML = '<p style="color: var(--danger);">Failed to load repositories.</p>';
            }
        }

        async function selectRepository(repoId) {
            selectedRepoId = repoId;
            document.querySelectorAll('.repo-card').forEach(el => el.classList.remove('active'));
            loadRepositories();

            const repo = await fetchAPI(`/repositories/${repoId}`);
            document.getElementById('active-repo-badge').textContent = repo.display_name;
            document.getElementById('current-repo-name').textContent = repo.display_name;
            document.getElementById('current-repo-path').textContent = repo.canonical_location;

            document.getElementById('repo-details-panel').classList.remove('hidden');
            document.getElementById('findings-panel').classList.remove('hidden');
            document.getElementById('audit-panel').classList.remove('hidden');
            document.getElementById('finding-detail-panel').classList.add('hidden');

            loadDiscovery(repoId);
            loadFindings(repoId);
            loadAuditEvents(repoId);
        }

        async function loadDiscovery(repoId) {
            try {
                const disc = await fetchAPI(`/repositories/${repoId}/discovery`);
                const langs = disc.languages ? Object.keys(disc.languages).join(', ') : 'None';
                const manifests = disc.manifests ? disc.manifests.join(', ') : 'None';
                document.getElementById('discovery-summary').innerHTML = `
                    <strong>Languages:</strong> ${langs} &bull; 
                    <strong>Manifests:</strong> ${manifests}
                `;
            } catch (e) {}
        }

        async function loadFindings(repoId) {
            const sev = document.getElementById('filter-severity').value;
            const stat = document.getElementById('filter-status').value;
            let url = `/repositories/${repoId}/findings?`;
            if (sev) url += `severity=${sev}&`;
            if (stat) url += `status=${stat}&`;

            try {
                const findings = await fetchAPI(url);
                currentFindings = findings;
                document.getElementById('findings-count').textContent = findings.length;
                const tbody = document.getElementById('findings-tbody');
                if (findings.length === 0) {
                    tbody.innerHTML = '<tr><td colspan="6" style="text-align: center; color: var(--text-muted);">No findings match criteria.</td></tr>';
                    return;
                }
                tbody.innerHTML = findings.map(f => `
                    <tr onclick="inspectFinding('${f.id}')">
                        <td><span class="badge badge-${f.severity}">${f.severity}</span></td>
                        <td style="font-family: var(--font-mono);">${f.rule_id}</td>
                        <td><strong>${f.title}</strong></td>
                        <td style="font-family: var(--font-mono); font-size: 0.8rem;">${f.file_path || '—'}:${f.start_line || ''}</td>
                        <td>${f.source_scanner}</td>
                        <td><span class="badge" style="background: #334155;">${f.status}</span></td>
                    </tr>
                `).join('');
            } catch (e) {
                document.getElementById('findings-tbody').innerHTML = '<tr><td colspan="6" style="color: var(--danger);">Error loading findings</td></tr>';
            }
        }

        async function inspectFinding(findingId) {
            selectedFindingId = findingId;
            const f = await fetchAPI(`/findings/${findingId}`);
            const panel = document.getElementById('finding-detail-panel');
            panel.classList.remove('hidden');

            const content = document.getElementById('finding-detail-content');
            content.innerHTML = `
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-bottom: 1rem;">
                    <div>
                        <p><strong>Rule ID:</strong> <code>${f.rule_id}</code></p>
                        <p><strong>Category:</strong> ${f.category}</p>
                        <p><strong>Severity:</strong> <span class="badge badge-${f.severity}">${f.severity}</span></p>
                        <p><strong>Confidence:</strong> ${f.confidence}</p>
                    </div>
                    <div>
                        <p><strong>Analyzed Commit SHA:</strong> <code>${f.commit_sha || 'N/A'}</code></p>
                        <p><strong>Source Scanner:</strong> ${f.source_scanner} (${f.scanner_version || 'v?'})</p>
                        <p><strong>Fingerprint:</strong> <small><code>${f.fingerprint}</code></small></p>
                        <p><strong>File Location:</strong> <code>${f.file_path || '—'}:${f.start_line || ''}</code></p>
                    </div>
                </div>
                <div style="margin-bottom: 0.8rem;">
                    <strong>Description:</strong>
                    <p style="color: var(--text-muted);">${f.description || f.title}</p>
                </div>
                <div>
                    <strong>Raw Scanner Evidence:</strong>
                    <pre class="json-pre">${JSON.stringify(f.source_evidence, null, 2)}</pre>
                </div>
            `;
            panel.scrollIntoView({ behavior: 'smooth' });
        }

        async function loadAuditEvents(repoId) {
            try {
                const events = await fetchAPI(`/repositories/${repoId}/audit-events`);
                const tbody = document.getElementById('audit-tbody');
                if (events.length === 0) {
                    tbody.innerHTML = '<tr><td colspan="4" style="text-align: center; color: var(--text-muted);">No audit events recorded yet.</td></tr>';
                    return;
                }
                tbody.innerHTML = events.map(e => `
                    <tr>
                        <td style="font-size: 0.8rem; color: var(--text-muted);">${e.timestamp}</td>
                        <td><code>${e.event_type}</code></td>
                        <td>${e.actor || 'system'}</td>
                        <td style="font-size: 0.8rem;">${JSON.stringify(e.details || {})}</td>
                    </tr>
                `).join('');
            } catch (e) {}
        }

        document.getElementById('register-repo-form').addEventListener('submit', async (e) => {
            e.preventDefault();
            const path = document.getElementById('repo-path').value;
            const name = document.getElementById('repo-name').value;
            await fetchAPI('/repositories/local', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path, display_name: name || undefined })
            });
            document.getElementById('repo-path').value = '';
            document.getElementById('repo-name').value = '';
            await loadRepositories();
        });

        document.getElementById('btn-start-scan').addEventListener('click', async () => {
            if (!selectedRepoId) return;
            const btn = document.getElementById('btn-start-scan');
            btn.disabled = true;
            btn.textContent = 'Scanning...';
            try {
                const res = await fetchAPI(`/repositories/${selectedRepoId}/scans`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({})
                });
                // Load executions
                const executions = await fetchAPI(`/scans/${res.id}/scanner-executions`);
                const execList = document.getElementById('scanner-executions-list');
                execList.innerHTML = `
                    <p style="margin-bottom: 0.5rem;"><strong>Status:</strong> <span class="badge badge-${res.status}">${res.status}</span> (Commit: <code>${res.base_commit_sha.substring(0, 8)}</code>)</p>
                    <table>
                        <thead><tr><th>Scanner</th><th>Version</th><th>Status</th><th>Exit Code</th></tr></thead>
                        <tbody>
                            ${executions.map(x => `
                                <tr>
                                    <td><strong>${x.scanner}</strong></td>
                                    <td>${x.version || '—'}</td>
                                    <td><span class="badge badge-${x.status.toLowerCase()}">${x.status}</span></td>
                                    <td><code>${x.exit_code !== null ? x.exit_code : '—'}</code></td>
                                </tr>
                            `).join('')}
                        </tbody>
                    </table>
                `;
                await loadFindings(selectedRepoId);
                await loadAuditEvents(selectedRepoId);
            } finally {
                btn.disabled = false;
                btn.textContent = 'Start Scan';
            }
        });

        document.getElementById('btn-create-repair').addEventListener('click', async () => {
            if (!selectedFindingId) return;
            const res = await fetchAPI(`/findings/${selectedFindingId}/repair-tasks`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({})
            });
            alert(`Repair task created! Task ID: ${res.id} (Status: ${res.status})`);
            if (selectedRepoId) {
                loadFindings(selectedRepoId);
                loadAuditEvents(selectedRepoId);
            }
        });

        document.getElementById('btn-close-detail').addEventListener('click', () => {
            document.getElementById('finding-detail-panel').classList.add('hidden');
        });

        document.getElementById('filter-severity').addEventListener('change', () => {
            if (selectedRepoId) loadFindings(selectedRepoId);
        });

        document.getElementById('filter-status').addEventListener('change', () => {
            if (selectedRepoId) loadFindings(selectedRepoId);
        });

        // Initial load
        loadRepositories();
    </script>
</body>
</html>
"""
