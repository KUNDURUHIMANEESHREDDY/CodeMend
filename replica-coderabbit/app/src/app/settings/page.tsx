"use client";

import { useState } from "react";

export default function Settings() {
  const [exported, setExported] = useState<string | null>(null);

  const downloadExport = (type: string) => {
    const params = new URLSearchParams({ type });
    fetch(`/api/export?${params.toString()}`)
      .then((res) => res.blob())
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `pullwise-${type}.csv`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        setExported(type);
        setTimeout(() => setExported(null), 3000);
      })
      .catch(console.error);
  };

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-3xl mx-auto">
        <h1 className="text-4xl font-bold text-text mb-8">Settings</h1>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Organization card */}
          <div className="card p-5">
            <h2 className="text-lg font-bold text-text mb-2">Organization</h2>
            <p className="text-text-muted text-sm mb-5">
              Manage org members, billing, and connections.
            </p>
          </div>

          {/* Integrations card */}
          <div className="card p-5">
            <h2 className="text-lg font-bold text-text mb-2">Integrations</h2>
            <p className="text-text-muted text-sm mb-4">
              Connect Slack, Discord, and MCP servers to receive review and CI
              notifications.
            </p>
            <a
              href="/settings/integrations"
              className="btn-sm btn-secondary flex items-center gap-2"
            >
              Manage integrations →
            </a>
          </div>

          {/* Custom labelers card */}
          <div className="card p-5">
            <h2 className="text-lg font-bold text-text mb-2">Custom labelers</h2>
            <p className="text-text-muted text-sm mb-4">
              Configure PR label rules (name, color, auto-apply) and the
              patterns that trigger them.
            </p>
            <a
              href="/settings/labelers"
              className="btn-sm btn-secondary flex items-center gap-2"
            >
              Manage labelers →
            </a>
          </div>

          {/* Post-merge actions card */}
          <div className="card p-5">
            <h2 className="text-lg font-bold text-text mb-2">Post-merge actions</h2>
            <p className="text-text-muted text-sm mb-4">
              Actions triggered automatically when a pull request is merged:
              notify Slack, delete the source branch, or tag a release.
            </p>
            <a
              href="/settings/post-merge-actions"
              className="btn-sm btn-secondary flex items-center gap-2"
            >
              Manage post-merge actions →
            </a>
          </div>

          {/* Data export card */}
          <div className="card p-5 lg:col-span-2">
            <h2 className="text-lg font-bold text-text mb-2">Data export</h2>
            <p className="text-text-muted text-sm mb-6">
              Export review, finding, CI pipeline, and integration data as CSV
              for analysis in external tools.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
              {[
                { label: "Reviews", type: "reviews" },
                { label: "Findings", type: "findings" },
                { label: "CI pipelines", type: "ci" },
                { label: "Integrations", type: "integrations" },
              ].map((item) => (
                <button
                  key={item.type}
                  onClick={() => downloadExport(item.type)}
                  className={`btn-sm flex items-center justify-center gap-2 rounded-md border ${
                    exported === item.type
                      ? "bg-[#FF570A] text-bg border-[#FF570A]"
                      : "border-border bg-surface hover:bg-surface-elevated text-text"
                  }`}
                >
                  {exported === item.type ? "Downloaded ✓" : `Download ${item.label}`}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
