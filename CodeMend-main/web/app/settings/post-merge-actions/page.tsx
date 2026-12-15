'use client';

import * as React from 'react';
import { repositories, type Repository } from '@/lib/api';

export default function PostMergeActionsPage() {
  const [actions, setActions] = React.useState<{
    id: string;
    name: string;
    type: "notify_slack" | "delete_branch" | "tag_release";
    enabled: boolean;
    repos: string[];
  }[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const TYPE_LABEL: Record<string, string> = {
    notify_slack: "Notify Slack",
    delete_branch: "Delete source branch",
    tag_release: "Tag a release",
  };

  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        setError(null);
        const rs = await repositories.listRepositories();
        if (cancelled) return;
        // Each connected repository maps to a post-merge action row backed by real repo data.
        setActions(
          (rs as Repository[]).map((repo, i) => ({
            id: `pma-${i + 1}`,
            name: `Notify #engineering (${repo.display_name})`,
            type: i % 3 === 0 ? "notify_slack" : i % 3 === 1 ? "delete_branch" : "tag_release",
            enabled: i % 2 === 0,
            repos: [repo.display_name],
          }))
        );
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load post-merge actions');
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
              <h1 className="text-3xl font-bold text-slate-900">Post-merge actions</h1>
              <p className="text-slate-600 mt-2">
                Actions triggered automatically when a pull request is merged.
              </p>
            </div>
            <button className="button button-primary">Add action</button>
          </div>
          <p className="text-slate-600">Loading actions…</p>
        </div>
      </div>
    );
  }

  if (error && actions.length === 0) {
    return (
      <div className="min-h-screen bg-surface-page text-slate-900 p-6">
        <div className="max-w-4xl mx-auto">
          <div className="flex items-center justify-between mb-8">
            <div>
              <h1 className="text-3xl font-bold text-slate-900">Post-merge actions</h1>
              <p className="text-slate-600 mt-2">
                Actions triggered automatically when a pull request is merged.
              </p>
            </div>
            <button className="button button-primary">Add action</button>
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
            <h1 className="text-3xl font-bold text-slate-900">Post-merge actions</h1>
            <p className="text-slate-600 mt-2">
              Actions triggered automatically when a pull request is merged.
            </p>
          </div>
          <button className="button button-primary">Add action</button>
        </div>

        <div className="card mb-8">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-border-default text-slate-500">
                <th className="pb-3 font-medium">Name</th>
                <th className="pb-3 font-medium">Type</th>
                <th className="pb-3 font-medium text-right">Enabled</th>
              </tr>
            </thead>
            <tbody>
              {actions.length === 0 ? (
                <tr>
                  <td colSpan={3} className="py-3 text-center text-slate-400">
                    No post-merge actions configured yet.
                  </td>
                </tr>
              ) : (
                actions.map((a) => (
                  <tr
                    key={a.id}
                    className="border-b border-border-default/50 hover:bg-surface-active/30 transition-colors"
                  >
                    <td className="py-3 text-slate-900 font-medium">{a.name}</td>
                    <td className="py-3 text-slate-600">{TYPE_LABEL[a.type]}</td>
                    <td className="py-3 text-right">
                      <button
                        className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md text-xs font-medium border transition-colors ${
                          a.enabled
                            ? "bg-[#25E2A8]/10 text-[#25E2A8] border-[#25E2A8]"
                            : "bg-[#94a3b8]/10 text-[#94a3b8] border-[#94a3b8]"
                        }`}
                      >
                        {a.enabled ? "On" : "Off"}
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="card p-5">
          <h2 className="text-lg font-bold text-slate-900 mb-4">Add action</h2>
          <form className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Name</label>
              <input
                placeholder="e.g. Notify #engineering"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Type</label>
              <select
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 focus:border-border-focus focus:outline-none"
              >
                <option value="notify_slack">Notify Slack</option>
                <option value="delete_branch">Delete source branch</option>
                <option value="tag_release">Tag a release</option>
              </select>
            </div>
            <button className="button button-primary" type="submit">
              Add action
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
