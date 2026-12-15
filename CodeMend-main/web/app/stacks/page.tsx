'use client';

import * as React from 'react';
import { findings, repositories, type Finding, type Repository } from '@/lib/api';

interface Stack {
  id: string;
  name: string;
  branch: string;
  prCount: number;
  status: 'review' | 'approved' | 'changes-requested' | 'merged';
  mergeStatus: 'ready' | 'blocked' | 'merged';
  lastActivity: string;
  prs: { number: string; title: string; status: string }[];
}

const stackStatusColor = (status: string) => {
  switch (status) {
    case 'approved': return 'bg-[#25E2A8] text-[#0f172a]';
    case 'changes-requested': return 'bg-[#fb540c]/10 text-[#fb540c]';
    case 'merged': return 'bg-slate-100 text-slate-600';
    default: return 'bg-[#687FF5]/10 text-[#687FF5]';
  }
};

const mergeStatusColor = (status: string) => {
  switch (status) {
    case 'merged': return 'bg-slate-100 text-slate-600';
    case 'blocked': return 'bg-[#fb540c]/10 text-[#fb540c]';
    default: return 'bg-[#25E2A8] text-[#0f172a]';
  }
};

export default function StacksPage() {
  const [stacks, setStacks] = React.useState<Stack[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  // Load repositories, then load findings per repository to build stacked PR groups.
  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        setError(null);
        const rs = await repositories.listRepositories();
        if (cancelled) return;

        const loadedStacks: Stack[] = [];
        for (const repo of rs) {
          if (cancelled) return;
          const repoFindings = await findings.listFindings(repo.id);

          const prs = repoFindings.map((f) => ({
            number: `#${f.id.slice(0, 6)}`,
            title: f.rule_id || f.title,
            status: f.status.charAt(0).toUpperCase() + f.status.slice(1),
          }));

          const hasCritical = repoFindings.some((f) => f.severity === 'critical');
          const hasHigh = repoFindings.some((f) => f.severity === 'high');
          const allMerged = repoFindings.every((f) => f.status === 'merged');
          const anyOpen = repoFindings.some((f) => f.status === 'open');

          let stackStatus: Stack['status'] = 'review';
          if (allMerged) stackStatus = 'merged';
          else if (hasCritical || hasHigh) stackStatus = 'changes-requested';
          else if (repoFindings.length > 0) stackStatus = 'approved';

          let mergeStatus: Stack['mergeStatus'] = 'ready';
          if (allMerged) mergeStatus = 'merged';
          else if (anyOpen) mergeStatus = 'blocked';

          loadedStacks.push({
            id: repo.id,
            name: repo.display_name,
            branch: repo.default_branch ?? 'main',
            prCount: prs.length,
            status: stackStatus,
            mergeStatus,
            lastActivity: 'Recent',
            prs,
          });
        }

        if (cancelled) return;
        setStacks(loadedStacks);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load stacks');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return (
      <div className="max-w-6xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">Stacks</h1>
            <p className="text-slate-600 mt-1">
              Manage stacked pull requests and their review status.
            </p>
          </div>
          <button className="button button-primary">New stack</button>
        </div>
        <p className="text-slate-600">Loading stacks…</p>
      </div>
    );
  }

  if (error && stacks.length === 0) {
    return (
      <div className="max-w-6xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">Stacks</h1>
            <p className="text-slate-600 mt-1">
              Manage stacked pull requests and their review status.
            </p>
          </div>
          <button className="button button-primary">New stack</button>
        </div>
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Stacks</h1>
          <p className="text-slate-600 mt-1">
            Manage stacked pull requests and their review status.
          </p>
        </div>
        <button className="button button-primary">New stack</button>
      </div>

      {error && stacks.length > 0 && (
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      )}

      {stacks.length === 0 && (
        <div className="card p-4">
          <p className="text-slate-600">
            No repositories found. Register a local repository to view stacked PR groups.
          </p>
        </div>
      )}

      <div className="grid gap-4">
        {stacks.map((stack) => (
          <section key={stack.id} className="card">
            <div className="flex items-center justify-between px-4 py-3 border-b border-border-default">
              <div>
                <h2 className="text-sm font-medium text-slate-900">{stack.name}</h2>
                <p className="text-xs text-slate-500 font-mono">
                  {stack.branch}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span
                  className={[
                    'text-xs font-medium px-2 py-0.5 rounded',
                    stackStatusColor(stack.status),
                  ].join(' ')}
                >
                  {stack.status.replace('-', ' ')}
                </span>
                <span
                  className={[
                    'text-xs font-medium px-2 py-0.5 rounded',
                    mergeStatusColor(stack.mergeStatus),
                  ].join(' ')}
                >
                  {stack.mergeStatus}
                </span>
              </div>
            </div>

            <div className="px-4 py-3">
              <div className="flex justify-between items-end mb-2">
                <span className="text-xs font-medium text-slate-600">
                  {stack.prCount} PRs
                </span>
                <span className="text-xs font-mono text-slate-400">
                  Last activity {stack.lastActivity}
                </span>
              </div>

              <div className="space-y-1">
                {stack.prs.map((pr) => (
                  <div
                    key={pr.number}
                    className="flex items-center justify-between p-2 rounded-md hover:bg-surface-hover transition-colors"
                  >
                    <div className="flex items-center gap-2">
                      <span className="text-slate-400 font-mono">{pr.number}</span>
                      <span className="text-sm text-slate-700">{pr.title}</span>
                    </div>
                    <span className="badge badge-default text-xs">
                      {pr.status}
                    </span>
                  </div>
                ))}
                {stack.prs.length === 0 && (
                  <div className="p-2 text-slate-500 text-xs text-center">
                    No PRs in this stack.
                  </div>
                )}
              </div>
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
