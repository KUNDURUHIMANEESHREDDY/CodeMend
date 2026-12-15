'use client';

import * as React from 'react';
import { findings, repositories, type Finding } from '@/lib/api';

const severityColor = (severity: string) => {
  switch (severity) {
    case 'critical': return 'bg-[#fb540c]/10 text-[#fb540c]';
    case 'high': return 'bg-[#fb540c]/10 text-[#fb540c]';
    case 'medium': return 'bg-[#F5A623]/10 text-[#F5A623]';
    case 'low': return 'bg-[#687FF5]/10 text-[#687FF5]';
    case 'info': return 'bg-slate-100 text-slate-600';
    default: return 'bg-slate-100 text-slate-600';
  }
};

const scannerStatusColor = (status: string) => {
  switch (status) {
    case 'passing': return 'bg-[#25E2A8]/10 text-[#25E2A8]';
    case 'failing': return 'bg-[#fb540c]/10 text-[#fb540c]';
    default: return 'bg-slate-100 text-slate-600';
  }
};

export default function SecurityPage() {
  const [repos, setRepos] = React.useState<{ id: string; display_name: string }[]>([]);
  const [repoId, setRepoId] = React.useState<string | null>(null);
  const [securityFindings, setSecurityFindings] = React.useState<Finding[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  // Load repositories on mount.
  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        setError(null);
        const rs = await repositories.listRepositories();
        if (cancelled) return;
        setRepos(rs);
        if (rs.length > 0) {
          setRepoId(rs[0].id);
        }
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load repositories');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Load security findings for the selected repository, filtered by security category.
  React.useEffect(() => {
    if (!repoId) return;
    let cancelled = false;
    (async () => {
      try {
        const fs = await findings.listFindings(repoId, { category: 'security' });
        if (cancelled) return;
        setSecurityFindings(fs);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load security findings');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [repoId]);

  // Derive scanner summary cards from real findings, grouped by source scanner.
  const scannerSummaries = React.useMemo(() => {
    const byScanner = new Map<string, Finding[]>();
    for (const f of securityFindings) {
      const key = f.source_scanner || 'unknown';
      const arr = byScanner.get(key) ?? [];
      arr.push(f);
      byScanner.set(key, arr);
    }
    return Array.from(byScanner.entries()).map(([scanner, fs]) => {
      const hasCritical = fs.some((f) => f.severity === 'critical');
      const hasHigh = fs.some((f) => f.severity === 'high');
      return {
        id: scanner,
        name: scanner.charAt(0).toUpperCase() + scanner.slice(1),
        status: hasCritical || hasHigh ? 'failing' : 'passing',
        findingCount: fs.length,
        lastScan: 'Just now',
      };
    });
  }, [securityFindings]);

  if (loading) {
    return (
      <div className="max-w-6xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">Security</h1>
            <p className="text-slate-600 mt-1">
              Monitor vulnerabilities, secrets, and compliance across your repositories.
            </p>
          </div>
          <button className="button button-primary">New scan</button>
        </div>
        <p className="text-slate-600">Loading security data…</p>
      </div>
    );
  }

  if (error && repos.length === 0 && securityFindings.length === 0) {
    return (
      <div className="max-w-6xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">Security</h1>
            <p className="text-slate-600 mt-1">
              Monitor vulnerabilities, secrets, and compliance across your repositories.
            </p>
          </div>
          <button className="button button-primary">New scan</button>
        </div>
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      </div>
    );
  }

  const selectedRepo = repos.find((r) => r.id === repoId);

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Security</h1>
          <p className="text-slate-600 mt-1">
            Monitor vulnerabilities, secrets, and compliance across your repositories.
          </p>
        </div>
        <div className="flex gap-2">
          <select
            value={repoId ?? ''}
            onChange={(e) => {
              const repo = repos.find((r) => r.id === e.target.value);
              if (repo) setRepoId(repo.id);
            }}
            className="border border-border-default rounded px-3 py-1.5 text-sm bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-accent"
            disabled={loading}
          >
            <option value="">Select repository</option>
            {repos.map((r) => (
              <option key={r.id} value={r.id}>{r.display_name}</option>
            ))}
          </select>
          <button
            className="button button-primary"
            disabled={!repoId || loading}
          >
            New scan
          </button>
        </div>
      </div>

      {error && (
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      )}

      {!repoId && (
        <div className="card p-4">
          <p className="text-slate-600">
            No repositories registered. Register a local repository to view security findings.
          </p>
        </div>
      )}

      {repoId && (
        <>
          <p className="text-xs text-slate-500 font-mono">
            Repository: {selectedRepo?.display_name ?? repoId}
          </p>

          {/* Scanner status cards */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {scannerSummaries.map((s) => (
              <section key={s.id} className="card p-4">
                <div className="flex items-center justify-between mb-2">
                  <div>
                    <h3 className="text-sm font-medium text-slate-900">{s.name}</h3>
                    <p className="text-xs text-slate-500 font-mono">Last scan {s.lastScan}</p>
                  </div>
                  <span
                    className={[
                      'text-xs font-medium px-2 py-0.5 rounded',
                      scannerStatusColor(s.status),
                    ].join(' ')}
                  >
                    {s.status}
                  </span>
                </div>
                <div className="flex items-baseline gap-1">
                  <span className="text-2xl font-semibold text-slate-900 font-mono">
                    {s.findingCount}
                  </span>
                  <span className="text-sm text-slate-500">findings</span>
                </div>
              </section>
            ))}
          </div>

          {/* Findings table */}
          <section className="card">
            <div className="flex items-center justify-between px-4 py-3 border-b border-border-default">
              <h2 className="text-sm font-medium text-slate-900">Recent findings</h2>
              <button className="text-xs text-slate-500 hover:text-slate-900">
                View all
              </button>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-border-default">
                    <th className="pb-2 text-slate-500 font-medium">Scanner</th>
                    <th className="pb-2 text-slate-500 font-medium">Rule</th>
                    <th className="pb-2 text-slate-500 font-medium">Severity</th>
                    <th className="pb-2 text-slate-500 font-medium">File</th>
                    <th className="pb-2 text-slate-500 font-medium">Line</th>
                    <th className="pb-2 text-slate-500 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {securityFindings.map((f) => (
                    <tr
                      key={f.id}
                      className="border-b border-border-subtle hover:bg-surface-hover transition-colors"
                    >
                      <td className="py-2 text-slate-700 font-mono text-xs">
                        {f.source_scanner || 'unknown'}
                      </td>
                      <td className="py-2 text-slate-700 font-medium">
                        {f.rule_id || f.title}
                      </td>
                      <td className="py-2">
                        <span
                          className={[
                            'text-xs font-medium px-2 py-0.5 rounded',
                            severityColor(f.severity),
                          ].join(' ')}
                        >
                          {f.severity}
                        </span>
                      </td>
                      <td className="py-2 text-slate-700 font-mono">{f.file_path}</td>
                      <td className="py-2 text-slate-700 font-mono">
                        {f.start_line ?? '—'}
                      </td>
                      <td className="py-2">
                        <span className="badge badge-default text-xs">
                          {f.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                  {securityFindings.length === 0 && (
                    <tr>
                      <td colSpan={6} className="py-4 text-slate-500 text-center">
                        No security findings.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
