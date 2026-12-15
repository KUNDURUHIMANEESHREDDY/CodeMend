'use client';

import * as React from 'react';
import { settings, repositories, type Setting } from '@/lib/api';

interface CategoryCard {
  id: string;
  label: string;
  description: string;
}

const categories: CategoryCard[] = [
  {
    id: 'general',
    label: 'Organization',
    description: 'Manage org members, billing, and connections.',
  },
  {
    id: 'severity',
    label: 'Integrations',
    description: 'Connect Slack, Discord, and MCP servers to receive review and CI notifications.',
  },
  {
    id: 'language',
    label: 'Custom labelers',
    description: 'Configure PR label rules (name, color, auto-apply) and the patterns that trigger them.',
  },
  {
    id: 'notification',
    label: 'MCP servers',
    description: 'Connect Model Context Protocol servers to extend CodeMend with external tools and data sources.',
  },
];

const categoryLinks: Record<string, string> = {
  general: '/settings',
  severity: '/settings/integrations',
  language: '/settings/labelers',
  notification: '/settings/mcp',
};

export default function SettingsPage() {
  const [settingItems, setSettingItems] = React.useState<Setting[]>([]);
  const [repoCount, setRepoCount] = React.useState(0);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        setError(null);
        const [ss, rs] = await Promise.all([
          settings.listSettings(),
          repositories.listRepositories(),
        ]);
        if (cancelled) return;
        setSettingItems(ss);
        setRepoCount(rs.length);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load settings');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const toggleSetting = async (setting: Setting) => {
    const previous = settingItems;
    setSettingItems((prev) =>
      prev.map((s) => (s.id === setting.id ? { ...s, enabled: !s.enabled } : s))
    );
    try {
      await settings.toggleSetting(setting.id, { enabled: !setting.enabled });
    } catch (e) {
      setError(
        e instanceof Error ? e.message : 'Failed to update setting'
      );
      setSettingItems(previous);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-surface-page text-slate-900 p-6">
        <div className="max-w-3xl mx-auto">
          <h1 className="text-3xl font-bold text-slate-900 mb-8">Settings</h1>
          <p className="text-slate-600">Loading settings…</p>
        </div>
      </div>
    );
  }

  if (error && settingItems.length === 0) {
    return (
      <div className="min-h-screen bg-surface-page text-slate-900 p-6">
        <div className="max-w-3xl mx-auto">
          <h1 className="text-3xl font-bold text-slate-900 mb-8">Settings</h1>
          <div className="card p-4 border border-red-200 bg-red-50 text-red-800 text-sm">
            {error}
          </div>
        </div>
      </div>
    );
  }

  const byCategory = settingItems.reduce(
    (acc, s) => {
      (acc[s.category] ??= []).push(s);
      return acc;
    },
    {} as Record<string, Setting[]>
  );

  return (
    <div className="min-h-screen bg-surface-page text-slate-900 p-6">
      <div className="max-w-3xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-3xl font-bold text-slate-900">Settings</h1>
            <p className="text-slate-600 mt-2">
              Manage organization, integrations, labelers, and MCP servers.
            </p>
          </div>
          <span className="text-xs text-slate-400 font-mono">
            {repoCount} repository{repoCount !== 1 ? 'ies' : ''} connected
          </span>
        </div>

        {error && settingItems.length > 0 && (
          <div className="card p-4 border border-red-200 bg-red-50 text-red-800 text-sm mb-6">
            {error}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {categories.map((cat) => {
            const items = byCategory[cat.id] ?? [];
            return (
              <div key={cat.id} className="card p-5">
                <h2 className="text-lg font-bold text-slate-900 mb-2">
                  {cat.label}
                </h2>
                <p className="text-slate-600 text-sm mb-4">
                  {cat.description}
                </p>
                {items.length > 0 ? (
                  <div className="space-y-3">
                    {items.map((s) => (
                      <div
                        key={s.id}
                        className="flex items-center justify-between p-3 rounded-md border border-border-default/50 bg-surface-card"
                      >
                        <div>
                          <p className="text-sm font-medium text-slate-900">
                            {s.label}
                          </p>
                          <p className="text-xs text-slate-500">
                            {s.description}
                          </p>
                        </div>
                        <button
                          onClick={() => toggleSetting(s)}
                          className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md text-xs font-medium border transition-colors ${
                            s.enabled
                              ? 'bg-[#25E2A8]/10 text-[#25E2A8] border-[#25E2A8]'
                              : 'bg-[#94a3b8]/10 text-[#94a3b8] border-[#94a3b8]'
                          }`}
                        >
                          {s.enabled ? 'On' : 'Off'}
                        </button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400 italic">
                    No settings in this category.
                  </p>
                )}
                <a
                  href={categoryLinks[cat.id] || '/settings'}
                  className="button button-secondary flex items-center gap-2 mt-4"
                >
                  Manage {cat.label} →
                </a>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
