"use client";

import { useCallback, useMemo, useState } from "react";

type Profile = "quiet" | "chill" | "assertive";

type RepoConfig = {
  id: string;
  name: string;
  profile: Profile;
  autoReviewOnPrOpen: boolean;
  autoReviewOnPush: boolean;
  overrideOrgDefaults: boolean;
  branches: string[];
  pathsInclude: string[];
  pathsExclude: string[];
};

type OrgDefaults = {
  profile: Profile;
  autoReviewOnPrOpen: boolean;
  autoReviewOnPush: boolean;
  branches: string[];
  pathsInclude: string[];
  pathsExclude: string[];
};

const defaultOrgDefaults: OrgDefaults = {
  profile: "chill",
  autoReviewOnPrOpen: true,
  autoReviewOnPush: true,
  branches: ["main", "develop"],
  pathsInclude: ["src/**"],
  pathsExclude: ["**/*.test.ts", "docs/**"],
};

const defaultRepo = (id: string, name: string): RepoConfig => ({
  id,
  name,
  profile: "chill",
  autoReviewOnPrOpen: true,
  autoReviewOnPush: true,
  overrideOrgDefaults: false,
  branches: [],
  pathsInclude: [],
  pathsExclude: [],
});

const initialRepos: RepoConfig[] = [
  defaultRepo("repo-1", "acme/demo-repo"),
  defaultRepo("repo-2", "acme/frontend"),
  defaultRepo("repo-3", "acme/mobile"),
];

function listToYaml(items: string[], indent = 2): string {
  if (items.length === 0) return "  []\n";
  const pad = " ".repeat(indent);
  return items.map((i) => `${pad}- "${i}"\n`).join("");
}

function boolYaml(value: boolean): string {
  return value ? "true" : "false";
}

function orgDefaultsToYaml(o: OrgDefaults): string {
  return [
    "# Organization defaults — PullWise\n",
    `profile: ${o.profile}\n`,
    "auto_review:\n",
    `  on_pr_open: ${boolYaml(o.autoReviewOnPrOpen)}\n`,
    `  on_push: ${boolYaml(o.autoReviewOnPush)}\n`,
    "branches:\n",
    listToYaml(o.branches, 2),
    "paths:\n",
    "  include:\n",
    listToYaml(o.pathsInclude, 4),
    "  exclude:\n",
    listToYaml(o.pathsExclude, 4),
  ].join("");
}

function repoOverridesToYaml(r: RepoConfig): string {
  const lines: string[] = [
    `# Repository overrides — ${r.name}\n`,
    `profile: ${r.profile}\n`,
    "auto_review:\n",
    `  on_pr_open: ${boolYaml(r.autoReviewOnPrOpen)}\n`,
    `  on_push: ${boolYaml(r.autoReviewOnPush)}\n`,
  ];
  if (r.branches.length > 0) {
    lines.push("branches:\n", listToYaml(r.branches, 2));
  }
  if (r.pathsInclude.length > 0 || r.pathsExclude.length > 0) {
    lines.push("paths:\n");
    if (r.pathsInclude.length > 0) {
      lines.push("  include:\n", listToYaml(r.pathsInclude, 4));
    }
    if (r.pathsExclude.length > 0) {
      lines.push("  exclude:\n", listToYaml(r.pathsExclude, 4));
    }
  }
  return lines.join("");
}

function mergeConfig(org: OrgDefaults, repo: RepoConfig): OrgDefaults {
  if (!repo.overrideOrgDefaults) return org;
  return {
    profile: repo.profile,
    autoReviewOnPrOpen: repo.autoReviewOnPrOpen,
    autoReviewOnPush: repo.autoReviewOnPush,
    branches: repo.branches.length > 0 ? repo.branches : org.branches,
    pathsInclude:
      repo.pathsInclude.length > 0 ? repo.pathsInclude : org.pathsInclude,
    pathsExclude:
      repo.pathsExclude.length > 0 ? repo.pathsExclude : org.pathsExclude,
  };
}

function configToYaml(label: string, c: OrgDefaults): string {
  return [
    `# Effective configuration — ${label}\n`,
    `# (org defaults merged with per-repo overrides; repo wins)\n`,
    `profile: ${c.profile}\n`,
    "auto_review:\n",
    `  on_pr_open: ${boolYaml(c.autoReviewOnPrOpen)}\n`,
    `  on_push: ${boolYaml(c.autoReviewOnPush)}\n`,
    "branches:\n",
    listToYaml(c.branches, 2),
    "paths:\n",
    "  include:\n",
    listToYaml(c.pathsInclude, 4),
    "  exclude:\n",
    listToYaml(c.pathsExclude, 4),
  ].join("");
}

function isValidYaml(text: string): boolean {
  const trimmed = text.trim();
  if (!trimmed) return false;
  const lines = trimmed.split("\n");
  for (const line of lines) {
    const t = line.trim();
    if (!t || t.startsWith("#")) continue;
    if (t.startsWith("- ")) continue;
    if (!t.includes(":")) return false;
  }
  return true;
}

export default function ReviewSettings() {
  const [orgDefaults, setOrgDefaults] = useState<OrgDefaults>(defaultOrgDefaults);
  const [repos, setRepos] = useState<RepoConfig[]>(initialRepos);
  const [editingRepoId, setEditingRepoId] = useState<string | null>(null);
  const [yamlText, setYamlText] = useState("");
  const [yamlValid, setYamlValid] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  const editingRepo = useMemo(
    () => repos.find((r) => r.id === editingRepoId),
    [repos, editingRepoId]
  );

  const selectedRepo = useMemo(
    () => repos.find((r) => r.overrideOrgDefaults) ?? repos[0],
    [repos]
  );

  const effectiveConfig = useMemo(
    () => mergeConfig(orgDefaults, selectedRepo),
    [orgDefaults, selectedRepo]
  );

  const previewYaml = useMemo(
    () => configToYaml(selectedRepo.name, effectiveConfig),
    [selectedRepo.name, effectiveConfig]
  );

  const handleSave = useCallback(() => {
    setSaving(true);
    setYamlValid(isValidYaml(yamlText));
    setTimeout(() => {
      setSaving(false);
      setSaved(true);
      setTimeout(() => setSaved(false), 1500);
    }, 700);
  }, [yamlText]);

  const handleOrgChange = useCallback(
    (key: keyof OrgDefaults, value: unknown) => {
      setOrgDefaults((prev) => ({ ...prev, [key]: value }));
      setSaved(false);
    },
    []
  );

  const handleRepoChange = useCallback(
    (id: string, key: keyof RepoConfig, value: unknown) => {
      setRepos((prev) =>
        prev.map((r) =>
          r.id === id ? { ...r, [key]: value } : r
        )
      );
      setSaved(false);
    },
    []
  );

  const handleToggleOverride = useCallback((id: string) => {
    setRepos((prev) =>
      prev.map((r) => {
        if (r.id !== id) return r;
        const next = !r.overrideOrgDefaults;
        return { ...r, overrideOrgDefaults: next, branches: [], pathsInclude: [], pathsExclude: [] };
      })
    );
    setSaved(false);
  }, []);

  const handleResetToOrg = useCallback((id: string) => {
    setRepos((prev) =>
      prev.map((r) =>
        r.id === id ? { ...r, overrideOrgDefaults: false, branches: [], pathsInclude: [], pathsExclude: [] } : r
      )
    );
    setSaved(false);
  }, []);

  const profileLabels: Record<Profile, string> = {
    quiet: "Quiet (fewer findings)",
    chill: "Chill (balanced)",
    assertive: "Assertive (more findings)",
  };

  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-6xl mx-auto">
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-4 mb-8">
          <div>
            <h1 className="text-4xl font-bold text-text">Review settings</h1>
            <p className="text-text-muted mt-2">
              Configure how PullWise reviews your pull requests.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              disabled={saving}
              onClick={handleSave}
              className={`btn btn-primary btn-sm ${!saving ? "" : "opacity-50 pointer-events-none"}`}
            >
              {saving ? "Saving…" : "Save changes"}
            </button>
            {saved && (
              <span className="badge badge-pass text-xs">Saved</span>
            )}
          </div>
        </div>

        {/* Org defaults */}
        <div className="card mb-8">
          <div className="p-6">
            <h2 className="text-lg font-bold text-text mb-4">Organization defaults</h2>
            <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
              <div className="space-y-3">
                <label className="label">Review profile</label>
                <select
                  value={orgDefaults.profile}
                  onChange={(e) => handleOrgChange("profile", e.target.value as Profile)}
                  className="input"
                >
                  {Object.entries(profileLabels).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-3">
                <label className="label flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={orgDefaults.autoReviewOnPrOpen}
                    onChange={(e) => handleOrgChange("autoReviewOnPrOpen", e.target.checked)}
                    className="w-4 h-4 rounded border-border-input text-accent bg-surface"
                  />
                  Auto-review on PR open
                </label>
              </div>
              <div className="space-y-3">
                <label className="label flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={orgDefaults.autoReviewOnPush}
                    onChange={(e) => handleOrgChange("autoReviewOnPush", e.target.checked)}
                    className="w-4 h-4 rounded border-border-input text-accent bg-surface"
                  />
                  Auto-review on push
                </label>
              </div>
            </div>
            <div className="mt-6 space-y-3">
              <label className="label">Branches to review</label>
              <div className="flex gap-2">
                {orgDefaults.branches.map((b) => (
                  <span key={b} className="badge badge-running text-xs">
                    {b}
                  </span>
                ))}
              </div>
              <div className="flex gap-2">
                <label className="label">Include paths</label>
                <select
                  multiple
                  size={3}
                  value={orgDefaults.pathsInclude}
                  onChange={(e) => handleOrgChange("pathsInclude", Array.from(e.target.selectedOptions, (o) => o.value))}
                  className="input h-32"
                >
                  {["src/**", "lib/**", "app/**", "docs/**", "config/**"].map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex gap-2">
                <label className="label">Exclude paths</label>
                <select
                  multiple
                  size={3}
                  value={orgDefaults.pathsExclude}
                  onChange={(e) => handleOrgChange("pathsExclude", Array.from(e.target.selectedOptions, (o) => o.value))}
                  className="input h-32"
                >
                  {["**/*.test.ts", "**/*.test.tsx", "docs/**", "dist/**", "node_modules/**"].map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="mt-4">
              <h3 className="text-xs font-medium text-text-muted uppercase tracking-wider mb-2">YAML preview</h3>
              <pre className="bg-surface-elevated p-4 rounded-md font-mono text-xs overflow-x-auto">{orgDefaultsToYaml(orgDefaults)}</pre>
            </div>
          </div>
        </div>

        {/* Per-repo overrides */}
        <div className="card">
          <div className="p-6">
            <h2 className="text-lg font-bold text-text mb-4">Per-repository overrides</h2>
            <div className="space-y-4">
              {repos.map((repo) => (
                <div key={repo.id} className="card p-4 border border-border/50">
                  <div className="flex items-start justify-between gap-4 mb-3">
                    <div className="flex-1">
                      <h3 className="text-sm font-medium text-text">{repo.name}</h3>
                      <p className="text-xs text-text-muted">
                        {repo.overrideOrgDefaults ? "Using custom settings" : "Inherits organization defaults"}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => handleToggleOverride(repo.id)}
                        className="btn btn-ghost btn-sm text-text-muted hover:text-text"
                      >
                        {repo.overrideOrgDefaults ? "Reset to org" : "Override org defaults"}
                      </button>
                    </div>
                  </div>
                  {repo.overrideOrgDefaults && (
                    <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6 pt-4 border-t border-border/50">
                      <div className="space-y-3">
                        <label className="label">Review profile</label>
                        <select
                          value={repo.profile}
                          onChange={(e) => handleRepoChange(repo.id, "profile", e.target.value as Profile)}
                          className="input"
                        >
                          {Object.entries(profileLabels).map(([key, label]) => (
                            <option key={key} value={key}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="space-y-3">
                        <label className="label flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={repo.autoReviewOnPrOpen}
                            onChange={(e) => handleRepoChange(repo.id, "autoReviewOnPrOpen", e.target.checked)}
                            className="w-4 h-4 rounded border-border-input text-accent bg-surface"
                          />
                          Auto-review on PR open
                        </label>
                      </div>
                      <div className="space-y-3">
                        <label className="label flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={repo.autoReviewOnPush}
                            onChange={(e) => handleRepoChange(repo.id, "autoReviewOnPush", e.target.checked)}
                            className="w-4 h-4 rounded border-border-input text-accent bg-surface"
                          />
                          Auto-review on push
                        </label>
                      </div>
                    </div>
                  )}
                  {!repo.overrideOrgDefaults && (
                    <div className="pt-4 text-xs text-text-muted">
                      No overrides set — this repository follows organization defaults.
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* YAML preview */}
        <div className="card mt-8">
          <div className="p-6">
            <h2 className="text-lg font-bold text-text mb-4">Effective configuration preview</h2>
            <div className="flex gap-2 mb-3">
              <label className="label">Repository</label>
              <select
                value={selectedRepo.name}
                onChange={(e) => setEditingRepoId(repos.find((r) => r.name === e.target.value)?.id ?? null)}
                className="input"
              >
                {repos.map((r) => (
                  <option key={r.id} value={r.name}>
                    {r.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="relative">
              <textarea
                value={previewYaml}
                readOnly
                className="w-full h-64 bg-surface-elevated p-4 rounded-md font-mono text-xs text-text/90 overflow-x-auto"
              />
              <button
                className="absolute right-3 top-3 btn btn-ghost btn-sm text-xs"
                onClick={() => navigator.clipboard.writeText(previewYaml)}
              >
                Copy
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
