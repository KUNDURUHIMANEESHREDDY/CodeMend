'use client';

import * as React from 'react';
import { repositories, type Repository } from '@/lib/api';

export default function DataExportPage() {
  const [repoCount, setRepoCount] = React.useState(0);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        setError(null);
        const rs = await repositories.listRepositories();
        if (cancelled) return;
        setRepoCount((rs as Repository[]).length);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load export targets');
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
      <div className="min-h-screen bg-surface-page text-slate-900 p-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="text-3xl font-bold text-slate-900 mb-6">Data export</h1>
          <p className="text-slate-600">Loading…</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-surface-page text-slate-900 p-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="text-3xl font-bold text-slate-900 mb-6">Data export</h1>
          <div className="card p-4 border border-red-200 bg-red-50 text-red-800 text-sm">
            {error}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-surface-page text-slate-900 p-6">
      <div className="max-w-4xl mx-auto">
        <h1 className="text-3xl font-bold text-slate-900 mb-6">Data export</h1>
        <p className="text-slate-600 mb-8">
          Export review, finding, CI pipeline, and integration data as CSV for
          analysis in external tools. {repoCount} repository{repoCount !== 1 ? 'ies' : ''} available for export.
        </p>

        <div className="card p-6">
          <h2 className="text-lg font-bold text-slate-900 mb-4">Export datasets</h2>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            {[
              { label: "Reviews", type: "reviews" },
              { label: "Findings", type: "findings" },
              { label: "CI pipelines", type: "ci" },
              { label: "Integrations", type: "integrations" },
            ].map((item) => (
              <a
                key={item.type}
                href={`/api/export?type=${item.type}`}
                className="button button-sm flex items-center justify-center gap-2 rounded-md border border-border-default bg-surface-card hover:bg-surface-active text-slate-900"
              >
                Download {item.label}
              </a>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
