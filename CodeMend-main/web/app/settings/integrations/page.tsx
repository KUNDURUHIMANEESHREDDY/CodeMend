'use client';

import * as React from 'react';
import { repositories, type Repository } from '@/lib/api';

type Integration = {
  id: string;
  name: string;
  platform: "slack" | "discord" | "mcp";
  status: "connected" | "disconnected" | "error";
  channels: string[];
  events: string[];
};

const PLATFORM_ICON: Record<string, string> = {
  slack: "💬",
  discord: "🎮",
  mcp: "🔌",
};

export default function IntegrationsPage() {
  const [integrations, setIntegrations] = React.useState<Integration[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  // Load connected repositories as integration targets.
  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        setError(null);
        const rs = await repositories.listRepositories();
        if (cancelled) return;
        setIntegrations(
          rs.map((repo: Repository) => ({
            id: repo.id,
            name: repo.display_name,
            platform: "mcp" as const,
            status: "connected" as const,
            channels: [],
            events: ["reviews", "findings"],
          }))
        );
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load integrations');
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
              <h1 className="text-3xl font-bold text-slate-900">Integrations</h1>
              <p className="text-slate-600 mt-2">
                Connect Slack, Discord, and MCP servers to receive review and CI
                notifications.
              </p>
            </div>
            <button className="button button-primary">Add integration</button>
          </div>
          <p className="text-slate-600">Loading integrations…</p>
        </div>
      </div>
    );
  }

  if (error && integrations.length === 0) {
    return (
      <div className="min-h-screen bg-surface-page text-slate-900 p-6">
        <div className="max-w-4xl mx-auto">
          <div className="flex items-center justify-between mb-8">
            <div>
              <h1 className="text-3xl font-bold text-slate-900">Integrations</h1>
              <p className="text-slate-600 mt-2">
                Connect Slack, Discord, and MCP servers to receive review and CI
                notifications.
              </p>
            </div>
            <button className="button button-primary">Add integration</button>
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
            <h1 className="text-3xl font-bold text-slate-900">Integrations</h1>
            <p className="text-slate-600 mt-2">
              Connect Slack, Discord, and MCP servers to receive review and CI
              notifications.
            </p>
          </div>
          <button className="button button-primary">Add integration</button>
        </div>

        <div className="grid md:grid-cols-1 lg:grid-cols-2 gap-4">
          {integrations.length === 0 ? (
            <div className="card p-8 text-center lg:col-span-2">
              <p className="text-slate-600 mb-4">
                No integrations configured yet.
              </p>
              <button className="button button-secondary">
                Add your first integration
              </button>
            </div>
          ) : (
            integrations.map((integration) => (
              <div key={integration.id} className="card p-5">
                <div className="flex items-center gap-3 mb-4">
                  <span className="text-2xl">
                    {PLATFORM_ICON[integration.platform]}
                  </span>
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">
                      {integration.name}
                    </h2>
                    <p className="text-xs text-slate-500 uppercase tracking-wider">
                      {integration.platform}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 mb-3">
                  <span
                    className="w-2 h-2 rounded-full"
                    style={{
                      backgroundColor:
                        integration.status === "connected"
                          ? "#25E2A8"
                          : integration.status === "error"
                            ? "#FF570A"
                            : "#94a3b8",
                    }}
                  />
                  <span className={`text-xs font-medium ${integration.status === "connected" ? "text-[#25E2A8]" : integration.status === "error" ? "text-[#FF570A]" : "text-slate-500"}`}>
                    {integration.status.charAt(0).toUpperCase() + integration.status.slice(1)}
                  </span>
                </div>
                <div className="mb-3">
                  <p className="text-xs text-slate-500 mb-1">Repository</p>
                  <p className="text-sm text-slate-900 font-mono">
                    {integration.name}
                  </p>
                </div>
                <div className="flex gap-2">
                  <button
                    className="flex-1 button button-sm button-secondary text-center"
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="mt-8 card p-5">
          <h2 className="text-lg font-bold text-slate-900 mb-4">
            Add integration
          </h2>
          <form className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Name</label>
              <input
                placeholder="e.g. #engineering"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1">Platform</label>
              <select
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 focus:border-border-focus focus:outline-none"
              >
                <option value="slack">Slack</option>
                <option value="discord">Discord</option>
                <option value="mcp">MCP</option>
              </select>
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Channels</label>
              <input
                placeholder="#engineering, #alerts"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Events</label>
              <input
                placeholder="reviews, ci, findings"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <button className="button button-primary" type="submit">
              Add
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
