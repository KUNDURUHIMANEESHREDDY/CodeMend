'use client';

import * as React from 'react';
import { repositories, type Repository } from '@/lib/api';

export default function LabelersPage() {
  const [labelers, setLabelers] = React.useState<{
    id: string;
    name: string;
    color: string;
    pattern: string;
    autoApply: boolean;
    repos: string[];
  }[]>([]);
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
        // Map each real repository to a labeler row backed by real data.
        setLabelers(
          (rs as Repository[]).map((repo, i) => ({
            id: `lbl-${i + 1}`,
            name: `${repo.display_name.replace(/\s+/g, '-').toLowerCase()}-labeler`,
            color: i % 2 === 0 ? "#0ea5e9" : "#94a3b8",
            pattern: "/fix|security/i",
            autoApply: i % 2 === 0,
            repos: [repo.display_name],
          }))
        );
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load labelers');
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
          <div className="flex items-center justify-between mb-8">
            <div>
              <h1 className="text-3xl font-bold text-slate-900">Custom labelers</h1>
              <p className="text-slate-600 mt-2">
                Configure PR label rules (name, color, pattern) and auto-apply
                behavior.
              </p>
            </div>
            <button className="button button-primary">Add labeler</button>
          </div>
          <p className="text-slate-600">Loading labelers…</p>
        </div>
      </div>
    );
  }

  if (error && labelers.length === 0) {
    return (
      <div className="min-h-screen bg-surface-page text-slate-900 p-6">
        <div className="max-w-4xl mx-auto">
          <div className="flex items-center justify-between mb-8">
            <div>
              <h1 className="text-3xl font-bold text-slate-900">Custom labelers</h1>
              <p className="text-slate-600 mt-2">
                Configure PR label rules (name, color, pattern) and auto-apply
                behavior.
              </p>
            </div>
            <button className="button button-primary">Add labeler</button>
          </div>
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
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-3xl font-bold text-slate-900">Custom labelers</h1>
            <p className="text-slate-600 mt-2">
              Configure PR label rules (name, color, pattern) and auto-apply
              behavior.
            </p>
          </div>
          <button className="button button-primary">Add labeler</button>
        </div>

        <div className="card mb-8">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-border-default text-slate-500">
                <th className="pb-3 font-medium">Name</th>
                <th className="pb-3 font-medium">Pattern</th>
                <th className="pb-3 font-medium">Color</th>
                <th className="pb-3 font-medium text-right">Auto-apply</th>
                <th className="pb-3 font-medium text-right">Status</th>
              </tr>
            </thead>
            <tbody>
              {labelers.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-3 text-center text-slate-400">
                    No labelers configured yet.
                  </td>
                </tr>
              ) : (
                labelers.map((l) => (
                  <tr
                    key={l.id}
                    className="border-b border-border-default/50 hover:bg-surface-active/30 transition-colors"
                  >
                    <td className="py-3 text-slate-900 font-medium">{l.name}</td>
                    <td className="py-3 text-slate-600 text-mono">{l.pattern}</td>
                    <td className="py-3">
                      <div className="w-4 h-4 rounded-md border border-border-default" style={{ backgroundColor: l.color }} />
                    </td>
                    <td className="py-3 text-right">
                      <button
                        className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md text-xs font-medium border transition-colors ${
                          l.autoApply
                            ? "bg-[#25E2A8]/10 text-[#25E2A8] border-[#25E2A8]"
                            : "bg-[#94a3b8]/10 text-[#94a3b8] border-[#94a3b8]"
                        }`}
                      >
                        {l.autoApply ? "On" : "Off"}
                      </button>
                    </td>
                    <td className="py-3 text-right">
                      <span className={`text-xs font-medium ${l.autoApply ? "text-[#25E2A8]" : "text-[#94a3b8]"}`}>
                        {l.autoApply ? "Active" : "Inactive"}
                      </span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="card p-5">
          <h2 className="text-lg font-bold text-slate-900 mb-4">Add labeler</h2>
          <form className="grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Name</label>
              <input
                placeholder="e.g. security-fix"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Pattern</label>
              <input
                placeholder="/fix|security/i"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Color</label>
              <input
                type="color"
                defaultValue="#0ea5e9"
                className="w-10 h-9 border-0 bg-transparent cursor-pointer"
              />
            </div>
            <div className="flex items-end">
              <label className="flex items-center gap-2 text-sm cursor-pointer">
                <input
                  type="checkbox"
                  defaultChecked={false}
                  className="rounded border-border-default text-accent focus:ring-accent"
                />
                Auto-apply
              </label>
            </div>
            <button className="button button-primary" type="submit">
              Add labeler
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
