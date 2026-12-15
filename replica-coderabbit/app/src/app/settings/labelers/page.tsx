"use client";

import { useEffect, useState } from "react";

type Labeler = {
  id: string;
  name: string;
  color: string;
  pattern: string;
  autoApply: boolean;
  repos: string[];
};

const STATUS_COLOR: Record<string, string> = {
  active: "#25E2A8",
  inactive: "#94a3b8",
};

export default function LabelersPage() {
  const [labelers, setLabelers] = useState<Labeler[]>([]);
  const [loading, setLoading] = useState(true);
  const [newName, setNewName] = useState("");
  const [newPattern, setNewPattern] = useState("");
  const [newColor, setNewColor] = useState("#FF570A");
  const [newAutoApply, setNewAutoApply] = useState(false);

  useEffect(() => {
    fetch("/api/labelers")
      .then((r) => r.json())
      .then((data: any) => setLabelers(data.labelers || []))
      .finally(() => setLoading(false));
  }, []);

  const addLabeler = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await fetch("/api/labelers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: newName,
        pattern: newPattern,
        color: newColor,
        auto_apply: newAutoApply,
      }),
    });
    if (res.ok) {
      const json = await res.json();
      setLabelers([...labelers, json.labeler]);
      setNewName("");
      setNewPattern("");
      setNewColor("#FF570A");
      setNewAutoApply(false);
    }
  };

  const toggleLabeler = async (id: string, current: boolean) => {
    await fetch(`/api/labelers/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ active: !current }),
    });
    setLabelers(labelers.map((l) => (l.id === id ? { ...l, autoApply: !current } : l)));
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-bg text-text p-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="text-4xl font-bold text-text mb-6">Custom labelers</h1>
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
            <h1 className="text-4xl font-bold text-text">Custom labelers</h1>
            <p className="text-text-muted mt-2">
              Configure PR label rules (name, color, pattern) and auto-apply
              behavior.
            </p>
          </div>
          <button className="btn-primary">Add labeler</button>
        </div>

        <div className="card mb-8">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-border text-text-muted">
                <th className="pb-3 font-medium">Name</th>
                <th className="pb-3 font-medium">Pattern</th>
                <th className="pb-3 font-medium">Color</th>
                <th className="pb-3 font-medium text-right">Auto-apply</th>
                <th className="pb-3 font-medium text-right">Status</th>
              </tr>
            </thead>
            <tbody>
              {labelers.map((l) => (
                <tr
                  key={l.id}
                  className="border-b border-border/50 hover:bg-surface-elevated/30 transition-colors"
                >
                  <td className="py-3 text-text font-medium">{l.name}</td>
                  <td className="py-3 text-text-muted font-mono">{l.pattern}</td>
                  <td className="py-3">
                    <div className="w-4 h-4 rounded-md border border-border" style={{ backgroundColor: l.color }} />
                  </td>
                  <td className="py-3 text-right">
                    <button
                      onClick={() => toggleLabeler(l.id, l.autoApply)}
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
              ))}
            </tbody>
          </table>
        </div>

        <div className="card p-5">
          <h2 className="text-lg font-bold text-text mb-4">Add labeler</h2>
          <form onSubmit={addLabeler} className="grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Name</label>
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. security-fix"
                className="input w-full"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs text-text-muted mb-1">Pattern</label>
              <input
                value={newPattern}
                onChange={(e) => setNewPattern(e.target.value)}
                placeholder="/fix|security/i"
                className="input w-full"
              />
            </div>
            <div>
              <label className="block text-xs text-text-muted mb-1">Color</label>
              <input
                type="color"
                value={newColor}
                onChange={(e) => setNewColor(e.target.value)}
                className="w-10 h-9 border-0 bg-transparent cursor-pointer"
              />
            </div>
            <div className="flex items-end">
              <label className="flex items-center gap-2 text-sm cursor-pointer">
                <input
                  type="checkbox"
                  checked={newAutoApply}
                  onChange={(e) => setNewAutoApply(e.target.checked)}
                  className="rounded border-border-input text-[#FF570A] focus:ring-[#FF570A]"
                />
                Auto-apply
              </label>
            </div>
            <button className="btn-primary" type="submit">
              Add labeler
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
