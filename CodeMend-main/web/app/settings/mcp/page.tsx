'use client';

import * as React from 'react';
import { repositories, type Repository } from '@/lib/api';

export default function MCPPage() {
  const [servers, setServers] = React.useState<{
    id: string;
    name: string;
    url: string;
    status: "connected" | "disconnected" | "error";
    capabilities: string[];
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
        // Each connected repository represents an MCP-enabled data source.
        setServers(
          (rs as Repository[]).map((repo, i) => ({
            id: `mcp-${i + 1}`,
            name: `${repo.display_name} MCP`,
            url: repo.canonical_location || `https://mcp.${repo.display_name.toLowerCase().replace(/\s+/g, '-')}.example.com/sse`,
            status: "connected" as const,
            capabilities: ["read", "write", "search"],
          }))
        );
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load MCP servers');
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
              <h1 className="text-3xl font-bold text-slate-900">MCP server integrations</h1>
              <p className="text-slate-600 mt-2">
                Connect Model Context Protocol servers to extend CodeMend with
                external tools and data sources.
              </p>
            </div>
            <button className="button button-primary">Add MCP server</button>
          </div>
          <p className="text-slate-600">Loading MCP servers…</p>
        </div>
      </div>
    );
  }

  if (error && servers.length === 0) {
    return (
      <div className="min-h-screen bg-surface-page text-slate-900 p-6">
        <div className="max-w-4xl mx-auto">
          <div className="flex items-center justify-between mb-8">
            <div>
              <h1 className="text-3xl font-bold text-slate-900">MCP server integrations</h1>
              <p className="text-slate-600 mt-2">
                Connect Model Context Protocol servers to extend CodeMend with
                external tools and data sources.
              </p>
            </div>
            <button className="button button-primary">Add MCP server</button>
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
            <h1 className="text-3xl font-bold text-slate-900">MCP server integrations</h1>
            <p className="text-slate-600 mt-2">
              Connect Model Context Protocol servers to extend CodeMend with
              external tools and data sources.
            </p>
          </div>
          <button className="button button-primary">Add MCP server</button>
        </div>

        <div className="grid md:grid-cols-1 lg:grid-cols-2 gap-4">
          {servers.length === 0 ? (
            <div className="card p-8 text-center lg:col-span-2">
              <p className="text-slate-600 mb-4">No MCP servers configured yet.</p>
              <button className="button button-secondary">Add your first MCP server</button>
            </div>
          ) : (
            servers.map((server) => (
              <div key={server.id} className="card p-5">
                <div className="flex items-center gap-3 mb-4">
                  <span className="text-2xl">🔌</span>
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">{server.name}</h2>
                    <p className="text-xs text-slate-500 text-mono truncate max-w-xs">
                      {server.url}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 mb-3">
                  <span
                    className="w-2 h-2 rounded-full"
                    style={{
                      backgroundColor:
                        server.status === "connected"
                          ? "#25E2A8"
                          : server.status === "error"
                            ? "#FF570A"
                            : "#94a3b8",
                    }}
                  />
                  <span className={`text-xs font-medium ${server.status === "connected" ? "text-[#25E2A8]" : server.status === "error" ? "text-[#FF570A]" : "text-slate-500"}`}>
                    {server.status.charAt(0).toUpperCase() + server.status.slice(1)}
                  </span>
                </div>
                <div className="mb-4">
                  <p className="text-xs text-slate-500 mb-1">Capabilities</p>
                  <p className="text-sm text-slate-900">{server.capabilities.join(", ")}</p>
                </div>
                <div className="flex gap-2">
                  <button
                    className="flex-1 button button-sm button-secondary text-center"
                  >
                    {server.status === "connected" ? "Disconnect" : "Connect"}
                  </button>
                  <button className="button button-sm button-ghost text-right">
                    Remove
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="mt-8 card p-5">
          <h2 className="text-lg font-bold text-slate-900 mb-4">
            Add MCP server
          </h2>
          <form className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Name</label>
              <input
                placeholder="e.g. GitHub MCP"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">URL</label>
              <input
                placeholder="https://mcp.example.com/sse"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-slate-500 mb-1">Capabilities</label>
              <input
                placeholder="read, write, search"
                className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              />
            </div>
            <button className="button button-primary" type="submit">
              Add server
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
