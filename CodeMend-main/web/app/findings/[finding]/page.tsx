import Link from 'next/link';
import { findings, repairTasks } from '@/lib/api';

interface Finding {
  id: string;
  title: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
  status: 'open' | 'fixed' | 'dismissed';
  file: string;
  line: number;
  description: string;
  suggestion: string;
  language: string;
  category: string;
  confidence: number;
  created: string;
  updated: string;
}

interface RepairTask {
  id: string;
  finding_id: string;
  status: string;
}

function severityBadgeClass(severity: Finding['severity']) {
  switch (severity) {
    case 'critical':
    case 'high':
      return 'badge badge-danger';
    case 'medium':
      return 'badge badge-warning';
    case 'low':
      return 'badge badge-success';
    case 'info':
      return 'badge badge-accent';
    default:
      return 'badge badge-default';
  }
}

function severityLabel(severity: Finding['severity']) {
  return severity.charAt(0).toUpperCase() + severity.slice(1);
}

function statusBadgeClass(status: Finding['status']) {
  switch (status) {
    case 'open':
      return 'badge badge-danger';
    case 'fixed':
      return 'badge badge-success';
    case 'dismissed':
      return 'badge badge-default';
    default:
      return 'badge badge-default';
  }
}

function statusLabel(status: Finding['status']) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function mapApiFindingToFinding(f: {
  id: string;
  fingerprint: string;
  category: string;
  rule_id: string | null;
  title: string;
  description: string;
  severity: string;
  confidence: number | null;
  status: string;
  file_path: string;
  start_line: number | null;
  end_line: number | null;
  source_scanner: string | null;
  source_evidence?: unknown;
  scanner_version: string | null;
  commit_sha: string | null;
}): Finding {
  return {
    id: f.id,
    title: f.title,
    severity: (f.severity as Finding['severity']) || 'info',
    status: (f.status as Finding['status']) || 'open',
    file: f.file_path,
    line: f.start_line ?? 0,
    description: f.description,
    suggestion: '',
    language: '',
    category: f.category,
    confidence: f.confidence ?? 0,
    created: '',
    updated: '',
  };
}

export default async function FindingDetailPage({
  params,
}: {
  params: Promise<{ finding: string }>;
}) {
  const { finding } = await params;

  let findingData: Finding | null = null;
  let repairTaskCreated = false;
  let error: string | null = null;
  let creatingRepair = false;

  try {
    // GET /findings/{finding_id} — fetch the finding detail from the API
    const apiFinding = await findings.getFinding(finding);
    findingData = mapApiFindingToFinding(apiFinding);
  } catch (err) {
    error = err instanceof Error ? err.message : 'Failed to load finding';
    console.error('Failed to load finding:', err);
  }

  async function handleCreateRepairTask() {
    if (!findingData) return;
    creatingRepair = true;
    try {
      // POST /findings/{finding_id}/repair-tasks — create a repair task
      const created = await repairTasks.createRepairTask(findingData.id);
      repairTaskCreated = true;
    } catch (err) {
      error = err instanceof Error ? err.message : 'Failed to create repair task';
      console.error('Failed to create repair task:', err);
    } finally {
      creatingRepair = false;
    }
  }

  if (error) {
    return (
      <div className="max-w-4xl mx-auto space-y-6 py-12">
        <div className="card p-8 text-center">
          <h1 className="text-2xl font-semibold text-slate-900">Error</h1>
          <p className="text-slate-600 mt-2">{error}</p>
          <Link href="/" className="button button-primary mt-4 inline-block">
            Back to overview
          </Link>
        </div>
      </div>
    );
  }

  if (!findingData) {
    return (
      <div className="max-w-4xl mx-auto space-y-6 py-12">
        <div className="card p-8 text-center">
          <h1 className="text-2xl font-semibold text-slate-900">Finding not found</h1>
          <p className="text-slate-600 mt-2">
            No finding with ID "{finding}" was found.
          </p>
          <Link href="/" className="button button-primary mt-4 inline-block">
            Back to overview
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-8">
      {/* Breadcrumb + back */}
      <nav className="flex items-center gap-2 text-sm text-slate-500">
        <Link
          href="/"
          className="hover:text-accent transition-colors"
        >
          Overview
        </Link>
        <span className="text-slate-400">›</span>
        <span className="text-slate-600">{findingData.id}</span>
      </nav>

      {/* Finding header */}
      <section className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">
              {findingData.title}
            </h1>
            <p className="text-slate-600 mt-1">
              {findingData.category} • {findingData.file}:{findingData.line}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <span className={severityBadgeClass(findingData.severity)}>
              {severityLabel(findingData.severity)}
            </span>
            <span className={statusBadgeClass(findingData.status)}>
              {statusLabel(findingData.status)}
            </span>
            <span className="badge badge-default">
              {findingData.confidence}%
            </span>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 text-sm">
          <div className="card p-3">
            <p className="text-slate-500 text-xs uppercase tracking-wider">ID</p>
            <p className="text-slate-900 font-medium text-mono">{findingData.id}</p>
          </div>
          <div className="card p-3">
            <p className="text-slate-500 text-xs uppercase tracking-wider">File</p>
            <p className="text-slate-900 font-medium text-mono truncate" title={findingData.file}>
              {findingData.file}
            </p>
          </div>
          <div className="card p-3">
            <p className="text-slate-500 text-xs uppercase tracking-wider">Line</p>
            <p className="text-slate-900 font-medium">{findingData.line}</p>
          </div>
          <div className="card p-3">
            <p className="text-slate-500 text-xs uppercase tracking-wider">Category</p>
            <p className="text-slate-900 font-medium">{findingData.category}</p>
          </div>
        </div>

        <div className="flex gap-3">
          <Link href="/" className="button button-primary inline-flex items-center gap-2">
            ← Back to PR
          </Link>
          {repairTaskCreated ? (
            <button className="button button-secondary" disabled>
              Repair task created
            </button>
          ) : (
            <button
              className="button button-secondary"
              onClick={handleCreateRepairTask}
              disabled={creatingRepair}
            >
              {creatingRepair ? 'Creating…' : 'Create repair task'}
            </button>
          )}
          <button className="button button-ghost">Dismiss</button>
          <button className="button button-ghost">Re-run scan</button>
        </div>
      </section>

      {/* Description / Body */}
      <section className="space-y-3">
        <h2 className="text-lg font-semibold text-slate-900">Description</h2>
        <div className="card p-5 prose-sm text-slate-600">
          <p>{findingData.description}</p>
        </div>
      </section>

      {/* Suggestion code block */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">Suggested fix</h2>
          <button className="button button-ghost button-sm text-slate-600">
            Copy
          </button>
        </div>
        <div className="card p-0 overflow-hidden">
          <div className="flex items-center justify-between px-3 py-1.5 text-xs border-b border-border-subtle bg-surface-hover">
            <span className="font-mono text-slate-500">{findingData.language || 'text'}</span>
            <span className="text-slate-400">line {findingData.line}</span>
          </div>
          <pre className="text-mono text-sm text-slate-700 overflow-x-auto p-4 whitespace-pre">
            {findingData.suggestion || 'No suggestion available.'}
          </pre>
        </div>
      </section>

      {/* Metadata */}
      <section className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div className="card p-4">
          <h3 className="text-sm font-semibold text-slate-900 mb-3">Timestamps</h3>
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between">
              <dt className="text-slate-500">Created</dt>
              <dd className="text-slate-900 font-medium">{findingData.created || '—'}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-500">Last updated</dt>
              <dd className="text-slate-900 font-medium">{findingData.updated || '—'}</dd>
            </div>
          </dl>
        </div>
        <div className="card p-4">
          <h3 className="text-sm font-semibold text-slate-900 mb-3">Severity breakdown</h3>
          <div className="flex items-center gap-3">
            <span className={`${severityBadgeClass(findingData.severity)} w-24`}>
              {severityLabel(findingData.severity)}
            </span>
            <span className="text-slate-600">
              {findingData.severity.charAt(0).toUpperCase() + findingData.severity.slice(1)} severity finding
            </span>
          </div>
        </div>
      </section>
    </div>
  );
}
