"use client";

import { useEffect, useState } from "react";

type MCPServer = {
  id: string;
  name: string;
  url: string;
  status: "connected" | "disconnected" | "error";
  capabilities: string[];
};

const STATUS_COLOR: Record<string, string> = {
  connected: "#25E2A8",
  disconnected: "#94a3b8",
  error: "#FF570A",
};

export default function MCPPage() {
  const [servers, setServers] = useState<MCPServer[]>([]);
  const [loading, setLoading] = useState(true);
  const [newName, setNewName] = useState("");
  const [newUrl, setNewUrl] = useState("");
  const [newCaps, setNewCaps] = useState("");

  useEffect(() => {
    fetch("/api/mcp-servers")
      .then((r) => r.json())
      .then((data: any) => setServers(data.servers || []))
      .finally(() => setLoading(false));
  }, []);

  const addServer = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await fetch("/api/mcp-servers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: newName,
        url: newUrl,
        capabilities: newCaps.split(",").map((s) => s.trim()).filter(Boolean),
      }),
    });
    if (res.ok) {
      const json = await res.json();
      setServers([...servers, json.server]);
      setNewName("");
      setNewUrl("");
      setNewCaps("");
    }
  };

  const toggleServer = async (id: string) => {
    await fetch(`/api/mcp-servers/${id}/toggle`, { method: "POST" });
    setServers(servers.map((s) => (s.id === id ? { ...s, status: s.status === "connected" ? "disconnected" : "connected" } : s)));
  };

  const removeServer = async (id: string) => {
    await fetch(`/api/mcp-servers/${id}`, { method: "DELETE" });
    setServers(servers.filter((s) => s.id !== id));
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-bg text-text p-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="text-4xl font-bold text-text mb-6">MCP server integrations</h1>
          <div className="card animate-pulse h-64 lg:col-span-2" />
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-4xl font-bold text-text">MCP server integrations</h1>
            <p className="text-text-muted mt-2">
              Connect Model Context Protocol servers to extend PullWise with
              external tools and data sources.
            </p>
          </div>
          <button className="btn-primary">Add MCP server</button>
        </div>

        <div className="grid md:grid-cols-1 lg:grid-cols-2 gap-4">
          {servers.length === 0 ? (
            <div className="card p-8 text-center lg:col-span-2">
              <p className="text-text-muted mb-4">No MCP servers configured yet.</p>
              <button className="btn-secondary">Add your first MCP server</button>
            </div>
          ) : (
            servers.map((server) => (
              <div key={server.id} className="card p-5">
                <div className="flex items-center gap-3 mb-4">
                  <span className="text-2xl">🔌</span>
                  <div>
                    <h2 className="text-lg font-bold text-text">{server.name}</h2>
                    <p className="text-xs text-text-muted font-mono truncate max-w-xs">{server.url}</p>
                  </div>
                </div>
                <div className="flex items-center gap-2 mb-3">
                  <span
                    className="w-2 h-2 rounded-full"
                    style={{ backgroundColor: STATUS_COLOR[server.status] }}
                  />
                  <span className={`text-xs font-medium ${server.status === "connected" ? "text-[#25E2A8]" : server.status === "error" ? "text-[#FF570A]" : "text-text-muted"}`}>
                    {server.status.charAt(0).toUpperCase() + server.status.slice(1)}
                  </span>
                </div>
                <div className="mb-4">
                  <p className="text-xs text-text-muted mb-1">Capabilities</p>
                  <p className="text-sm text-text">{server.capabilities.join(", ")}</p>
                </div>
                <div className="flex gap-2">
                  <button
                    className="flex-1 btn-sm btn-secondary text-center"
                    onClick={() => toggleServer(server.id)}
                  >
                    {server.status === "connected" ? "Disconnect" : "Connect"}
                  </button>
                  <button
                    className="btn-sm btn-ghost text-right"
                    onClick={() => removeServer(server.id)}
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="mt-8 card p-5">
          <h2 className="text-lg font-bold text-text mb-4">Add MCP server</h2>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const res = await fetch("/api/mcp-servers", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  name: newName,
                  url: newUrl,
                  capabilities: newCaps.split(",").map((s) => s.trim()).filter(Boolean),
                }),
              });
              if (res.ok) {
                const json = await res.json();
                setServers([...servers, json.server]);
                setNewName("");
                setNewUrl("");
                setNewCaps("");
              }
            }}
            className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end"
          >
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Name</label>
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. GitHub MCP"
                className="input w-full"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">URL</label>
              <input
                value={newUrl}
                onChange={(e) => setNewUrl(e.target.value)}
                placeholder="https://mcp.example.com/sse"
                className="input w-full"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Capabilities</label>
              <input
                value={newCaps}
                onChange={(e) => setNewCaps(e.target.value)}
                placeholder="read, write, search"
                className="input w-full"
              />
            </div>
            <button className="btn-primary" type="submit">
              Add server
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
