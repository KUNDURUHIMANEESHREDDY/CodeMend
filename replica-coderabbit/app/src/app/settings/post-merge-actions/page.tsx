"use client";

import { useEffect, useState } from "react";

type PostMergeAction = {
  id: string;
  name: string;
  type: "notify_slack" | "delete_branch" | "tag_release";
  enabled: boolean;
  repos: string[];
};

const TYPE_LABEL: Record<string, string> = {
  notify_slack: "Notify Slack",
  delete_branch: "Delete source branch",
  tag_release: "Tag a release",
};

export default function PostMergeActionsPage() {
  const [actions, setActions] = useState<PostMergeAction[]>([]);
  const [loading, setLoading] = useState(true);
  const [newName, setNewName] = useState("");
  const [newType, setNewType] = useState<"notify_slack" | "delete_branch" | "tag_release">("notify_slack");

  useEffect(() => {
    fetch("/api/post-merge-actions")
      .then((r) => r.json())
      .then((data: any) => setActions(data.actions || []))
      .finally(() => setLoading(false));
  }, []);

  const addAction = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await fetch("/api/post-merge-actions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: newName, type: newType }),
    });
    if (res.ok) {
      const json = await res.json();
      setActions([...actions, json.action]);
      setNewName("");
      setNewType("notify_slack");
    }
  };

  const toggleAction = async (id: string, current: boolean) => {
    await fetch(`/api/post-merge-actions/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: !current }),
    });
    setActions(actions.map((a) => (a.id === id ? { ...a, enabled: !current } : a)));
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-bg text-text p-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="text-4xl font-bold text-text mb-6">Post-merge actions</h1>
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
            <h1 className="text-4xl font-bold text-text">Post-merge actions</h1>
            <p className="text-text-muted mt-2">
              Actions triggered automatically when a pull request is merged.
            </p>
          </div>
          <button className="btn-primary">Add action</button>
        </div>

        <div className="card mb-8">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-border text-text-muted">
                <th className="pb-3 font-medium">Name</th>
                <th className="pb-3 font-medium">Type</th>
                <th className="pb-3 font-medium text-right">Enabled</th>
              </tr>
            </thead>
            <tbody>
              {actions.map((a) => (
                <tr
                  key={a.id}
                  className="border-b border-border/50 hover:bg-surface-elevated/30 transition-colors"
                >
                  <td className="py-3 text-text font-medium">{a.name}</td>
                  <td className="py-3 text-text-muted">{TYPE_LABEL[a.type]}</td>
                  <td className="py-3 text-right">
                    <button
                      onClick={() => toggleAction(a.id, a.enabled)}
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
              ))}
            </tbody>
          </table>
        </div>

        <div className="card p-5">
          <h2 className="text-lg font-bold text-text mb-4">Add action</h2>
          <form onSubmit={addAction} className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Name</label>
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. Notify #engineering"
                className="input w-full"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Type</label>
              <select
                value={newType}
                onChange={(e) => setNewType(e.target.value as any)}
                className="input w-full"
              >
                <option value="notify_slack">Notify Slack</option>
                <option value="delete_branch">Delete source branch</option>
                <option value="tag_release">Tag a release</option>
              </select>
            </div>
            <button className="btn-primary" type="submit">
              Add action
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
