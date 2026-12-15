"use client";

import { useEffect, useState } from "react";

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

const STATUS_COLOR: Record<string, string> = {
  connected: "#25E2A8",
  disconnected: "#94a3b8",
  error: "#FF570A",
};

export default function IntegrationsPage() {
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [loading, setLoading] = useState(true);
  const [newName, setNewName] = useState("");
  const [newPlatform, setNewPlatform] = useState<"slack" | "discord" | "mcp">("slack");
  const [newChannels, setNewChannels] = useState("");
  const [newEvents, setNewEvents] = useState("");

  useEffect(() => {
    fetch("/api/integrations")
      .then((r) => r.json())
      .then((data: any) => setIntegrations(data.integrations || []))
      .catch(() => setLoading(false))
      .finally(() => setLoading(false));
  }, []);

  const addIntegration = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await fetch("/api/integrations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: newName,
        platform: newPlatform,
        channels: newChannels.split(",").map((s) => s.trim()).filter(Boolean),
        events: newEvents.split(",").map((s) => s.trim()).filter(Boolean),
      }),
    });
    if (res.ok) {
      const json = await res.json();
      setIntegrations([...integrations, json.integration]);
      setNewName("");
      setNewChannels("");
      setNewEvents("");
    }
  };

  const removeIntegration = async (id: string) => {
    await fetch(`/api/integrations/${id}`, { method: "DELETE" });
    setIntegrations(integrations.filter((i) => i.id !== id));
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-bg text-text p-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="text-4xl font-bold text-text mb-6">Integrations</h1>
          <div className="card animate-pulse h-64" />
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-4xl font-bold text-text">Integrations</h1>
            <p className="text-text-muted mt-2">
              Connect Slack, Discord, and MCP servers to receive review and CI
              notifications.
            </p>
          </div>
          <button className="btn-primary" onClick={(e) => {
            e.preventDefault();
            document.getElementById("add-integration")?.scrollIntoView();
          }}>
            Add integration
          </button>
        </div>

        <div className="grid md:grid-cols-1 lg:grid-cols-2 gap-4">
          {integrations.length === 0 ? (
            <div className="card p-8 text-center lg:col-span-2">
              <p className="text-text-muted mb-4">No integrations configured yet.</p>
              <button
                className="btn-secondary"
                onClick={(e) => {
                  e.preventDefault();
                  document.getElementById("add-integration")?.scrollIntoView();
                }}
              >
                Add your first integration
              </button>
            </div>
          ) : (
            integrations.map((integration) => (
              <div key={integration.id} className="card p-5">
                <div className="flex items-center gap-3 mb-4">
                  <span className="text-2xl">{PLATFORM_ICON[integration.platform]}</span>
                  <div>
                    <h2 className="text-lg font-bold text-text">{integration.name}</h2>
                    <p className="text-xs text-text-muted uppercase tracking-wider">
                      {integration.platform}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 mb-3">
                  <span
                    className="w-2 h-2 rounded-full"
                    style={{ backgroundColor: STATUS_COLOR[integration.status] }}
                  />
                  <span className={`text-xs font-medium ${integration.status === "connected" ? "text-[#25E2A8]" : integration.status === "error" ? "text-[#FF570A]" : "text-text-muted"}`}>
                    {integration.status.charAt(0).toUpperCase() + integration.status.slice(1)}
                  </span>
                </div>
                <div className="mb-3">
                  <p className="text-xs text-text-muted mb-1">Channels</p>
                  <p className="text-sm text-text">{integration.channels.join(", ")}</p>
                </div>
                <div className="mb-4">
                  <p className="text-xs text-text-muted mb-1">Events</p>
                  <p className="text-sm text-text">{integration.events.join(", ")}</p>
                </div>
                <div className="flex gap-2">
                  <button
                    className="flex-1 btn-sm btn-secondary text-center"
                    onClick={() => removeIntegration(integration.id)}
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div id="add-integration" className="mt-8 card p-5">
          <h2 className="text-lg font-bold text-text mb-4">Add integration</h2>
          <form onSubmit={addIntegration} className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Name</label>
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. #engineering"
                className="input w-full"
              />
            </div>
            <div>
              <label className="block text-xs text-text-muted mb-1">Platform</label>
              <select
                value={newPlatform}
                onChange={(e) => setNewPlatform(e.target.value as any)}
                className="input w-full"
              >
                <option value="slack">Slack</option>
                <option value="discord">Discord</option>
                <option value="mcp">MCP</option>
              </select>
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Channels</label>
              <input
                value={newChannels}
                onChange={(e) => setNewChannels(e.target.value)}
                placeholder="#engineering, #alerts"
                className="input w-full"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Events</label>
              <input
                value={newEvents}
                onChange={(e) => setNewEvents(e.target.value)}
                placeholder="reviews, ci, findings"
                className="input w-full"
              />
            </div>
            <button className="btn-primary" type="submit">
              Add
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
