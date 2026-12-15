'use client';

import * as React from 'react';
import { settings, type Setting } from '@/lib/api';

interface ReviewSetting extends Setting {
  // `enabled` is the live, server-persisted toggle state.
}

export default function ReviewSettingsPage() {
  const [items, setItems] = React.useState<ReviewSetting[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [saved, setSaved] = React.useState<boolean | null>(null);

  const sections = [
    { id: 'general', label: 'General' },
    { id: 'severity', label: 'Severity threshold' },
    { id: 'language', label: 'Languages' },
    { id: 'notification', label: 'Notifications' },
  ];

  // Load review settings from the API on mount.
  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        setError(null);
        const all = await settings.listSettings();
        if (cancelled) return;
        setItems(all);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load review settings');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const handleToggle = async (setting: ReviewSetting) => {
    const nextEnabled = !setting.enabled;
    setItems((prev) =>
      prev.map((s) => (s.id === setting.id ? { ...s, enabled: nextEnabled } : s))
    );
    setError(null);
    try {
      const updated = await settings.toggleSetting(setting.id, { enabled: nextEnabled });
      setItems((prev) =>
        prev.map((s) => (s.id === setting.id ? { ...s, enabled: updated.enabled } : s))
      );
      setSaved(null);
    } catch (e) {
      // Revert the optimistic update on failure.
      setItems((prev) =>
        prev.map((s) => (s.id === setting.id ? { ...s, enabled: setting.enabled } : s))
      );
      setError(e instanceof Error ? e.message : `Failed to toggle ${setting.label}`);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      await Promise.all(
        items.map((s) => settings.toggleSetting(s.id, { enabled: s.enabled }))
      );
      setSaved(true);
      setTimeout(() => setSaved(null), 2000);
    } catch (e) {
      setSaved(false);
      setError(e instanceof Error ? e.message : 'Failed to save review settings');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">Review settings</h1>
            <p className="text-slate-600 mt-1">
              Configure how CodeMend reviews your repositories.
            </p>
          </div>
        </div>
        <p className="text-slate-600">Loading settings…</p>
      </div>
    );
  }

  if (error && items.length === 0) {
    return (
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">Review settings</h1>
            <p className="text-slate-600 mt-1">
              Configure how CodeMend reviews your repositories.
            </p>
          </div>
        </div>
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Review settings</h1>
          <p className="text-slate-600 mt-1">
            Configure how CodeMend reviews your repositories.
          </p>
        </div>
        <button
          className="button button-primary"
          disabled={saving}
          onClick={handleSave}
        >
          {saving ? 'Saving…' : 'Save changes'}
        </button>
      </div>

      {saved && (
        <p className="text-xs text-green-700 bg-green-50 px-3 py-1.5 rounded-md">
          Changes saved.
        </p>
      )}

      {error && (
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      )}

      <div className="grid gap-4">
        {sections.map((section) => {
          const sectionSettings = items.filter((s) => s.category === section.id);
          return (
            <section key={section.id} className="card">
              <h2 className="text-sm font-medium text-slate-900 mb-3">
                {section.label}
              </h2>
              <div className="space-y-2">
                {sectionSettings.map((s) => (
                  <div
                    key={s.id}
                    className="flex items-center justify-between p-2 rounded-md hover:bg-surface-hover transition-colors"
                  >
                    <div className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        id={s.id}
                        checked={s.enabled}
                        onChange={() => handleToggle(s)}
                        disabled={loading}
                        className="w-4 h-4 rounded border-border-default text-accent focus:ring-accent"
                      />
                      <div>
                        <label
                          htmlFor={s.id}
                          className="block text-sm font-medium text-slate-900"
                        >
                          {s.label}
                        </label>
                        <p className="text-xs text-slate-500">{s.description}</p>
                      </div>
                    </div>
                    <span className="text-xs font-mono text-slate-400">
                      {s.id}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          );
        })}
      </div>

      <div className="card pt-4 pb-6">
        <div className="flex items-center justify-between text-sm">
          <span className="text-slate-600">Theme</span>
          <div className="flex items-center gap-2">
            <button
              className="button button-ghost button-sm px-2"
              onClick={() => {
                document.documentElement.classList.remove('dark');
                localStorage.setItem('theme', 'light');
              }}
            >
              Light
            </button>
            <button
              className="button button-ghost button-sm px-2"
              onClick={() => {
                document.documentElement.classList.add('dark');
                localStorage.setItem('theme', 'dark');
              }}
            >
              Dark
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
