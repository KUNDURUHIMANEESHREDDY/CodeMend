import Link from 'next/link';
import { scans, repairAttempts, ScanResponse, VerificationCheck, ApiError } from '@/lib/api';

interface VerifyRun {
  id: string;
  name: string;
  status: 'passed' | 'failed' | 'running' | 'pending';
  commit: string;
  duration: string;
  findings: number;
}

interface StatCard {
  label: string;
  value: number | string;
  variant: 'default' | 'accent' | 'success' | 'warning' | 'danger';
}

function statusBadgeClass(status: VerifyRun['status']) {
  switch (status) {
    case 'passed':
      return 'badge badge-success';
    case 'failed':
      return 'badge badge-danger';
    case 'running':
      return 'badge badge-accent';
    case 'pending':
      return 'badge badge-default';
    default:
      return 'badge badge-default';
  }
}

function statusLabel(status: VerifyRun['status']) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function mapScanStatusToRunStatus(status: string): VerifyRun['status'] {
  switch (status) {
    case 'completed':
    case 'passed':
      return 'passed';
    case 'failed':
      return 'failed';
    case 'running':
    case 'in_progress':
      return 'running';
    case 'pending':
    case 'queued':
      return 'pending';
    default:
      return 'pending';
  }
}

export default async function VerifyPage({
  searchParams,
}: {
  searchParams: { scan_id?: string; attempt_id?: string };
}) {
  const scanId = searchParams.scan_id;
  const attemptId = searchParams.attempt_id;

  let scanData: ScanResponse | null = null;
  let verificationData: VerificationCheck[] = [];
  let error: string | null = null;
  let loading = true;

  try {
    const scanPromise = scanId ? scans.getScan(scanId) : Promise.resolve(null as ScanResponse | null);
    const verificationPromise = attemptId
      ? repairAttempts.getVerification(attemptId)
      : Promise.resolve([] as VerificationCheck[]);

    const [scanResult, verificationResult] = await Promise.all([scanPromise, verificationPromise]);

    scanData = scanResult ?? null;
    verificationData = verificationResult;
  } catch (err) {
    const apiErr = err as ApiError;
    error =
      apiErr.body &&
      typeof apiErr.body === 'object' &&
      'message' in apiErr.body
        ? (apiErr.body as { message?: string }).message ?? apiErr.message
        : apiErr.message;
    console.error('Failed to load verification data:', err);
  } finally {
    loading = false;
  }

  const runs: VerifyRun[] = scanData
    ? [
        {
          id: scanData.id,
          name: `Scan — ${scanData.repository_id}`,
          status: mapScanStatusToRunStatus(scanData.status),
          commit: scanData.base_commit_sha,
          duration: '—',
          findings: 0,
        },
      ]
    : [];

  const passed = runs.filter((r) => r.status === 'passed').length;
  const failed = runs.filter((r) => r.status === 'failed').length;
  const running = runs.filter((r) => r.status === 'running').length;
  const pending = runs.filter((r) => r.status === 'pending').length;

  const dynamicStats: StatCard[] = [
    { label: 'Total runs', value: runs.length, variant: 'default' },
    { label: 'Passed', value: passed, variant: 'success' },
    { label: 'Failed', value: failed, variant: 'danger' },
    { label: 'Running', value: running, variant: 'accent' },
    { label: 'Pending', value: pending, variant: 'default' },
  ];

  const passedChecks = verificationData.filter((c) => c.status === 'passed').length;
  const failedChecks = verificationData.filter((c) => c.status === 'failed').length;
  const runningChecks = verificationData.filter((c) => c.status === 'running').length;

  const verificationStats: StatCard[] = [
    { label: 'Total checks', value: verificationData.length, variant: 'default' },
    { label: 'Passed', value: passedChecks, variant: 'success' },
    { label: 'Failed', value: failedChecks, variant: 'danger' },
    { label: 'Running', value: runningChecks, variant: 'accent' },
  ];

  if (loading || (!scanData && !error && !scanId)) {
    return (
      <div className="max-w-6xl mx-auto space-y-10">
        <section className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">Verify runs</h1>
            <p className="text-slate-600 mt-1">
              Verification pipeline runs for scanned repositories and PRs.
            </p>
          </div>
          <div className="flex gap-3">
            <Link href="/" className="button button-primary inline-flex items-center gap-2">
              ← Back to overview
            </Link>
            <button className="button button-ghost">Refresh</button>
          </div>
        </section>

        {scanId || attemptId ? (
          <div className="card p-8 text-center">
            <p className="text-slate-600">Loading verification data...</p>
          </div>
        ) : (
          <div className="card p-8 text-center">
            <h2 className="text-lg font-semibold text-slate-900 mb-4">Select a scan to verify</h2>
            <p className="text-slate-600 mb-4">
              Use a scan ID to view real run status and verification results from the API.
            </p>
            <div className="flex justify-center">
              <input
                type="text"
                placeholder="scan_id"
                className="border border-border-default p-2 text-sm w-48"
              />
              {' '}
              <input
                type="text"
                placeholder="attempt_id (optional)"
                className="border border-border-default p-2 text-sm w-48"
              />
              {' '}
              <button className="button button-primary">Load</button>
            </div>
          </div>
        )}
      </div>
    );
  }

  if (error) {
    return (
      <div className="max-w-6xl mx-auto space-y-10">
        <section className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">Verify runs</h1>
            <p className="text-slate-600 mt-1">
              Verification pipeline runs for scanned repositories and PRs.
            </p>
          </div>
          <div className="flex gap-3">
            <Link href="/" className="button button-primary inline-flex items-center gap-2">
              ← Back to overview
            </Link>
            <button className="button button-ghost">Refresh</button>
          </div>
        </section>

        <div className="card p-8 text-center border-border-danger">
          <h2 className="text-lg font-semibold text-slate-900">Error loading verification data</h2>
          <p className="text-slate-600 mt-2">{error}</p>
          <Link href="/" className="button button-primary mt-4 inline-block">
            Back to overview
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto space-y-10">
      {/* Header */}
      <section className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">Verify runs</h1>
          <p className="text-slate-600 mt-1">
            Verification pipeline runs for scanned repositories and PRs.
          </p>
        </div>
        <div className="flex gap-3">
          <Link href="/" className="button button-primary inline-flex items-center gap-2">
            ← Back to overview
          </Link>
          <button className="button button-ghost">Refresh</button>
        </div>
      </section>

      {/* Stats cards */}
      <section className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-5 gap-4">
        {dynamicStats.map((stat) => (
          <div key={stat.label} className="card p-5">
            <p className="text-slate-500 text-xs uppercase tracking-wider">
              {stat.label}
            </p>
            <p className={`text-3xl font-semibold mt-1 font-mono ${stat.variant === 'success' ? 'text-[#25E2A8]' : stat.variant === 'danger' ? 'text-[#fb540c]' : stat.variant === 'accent' ? 'text-[#687FF5]' : 'text-slate-900'}`}>
              {stat.value}
            </p>
          </div>
        ))}
      </section>

      {/* Runs table */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">Recent runs</h2>
          <span className="badge badge-default">
            {runs.length} run{runs.length !== 1 ? 's' : ''}
          </span>
        </div>
        <div className="card overflow-hidden">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-border-default bg-surface-hover">
                <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                  ID
                </th>
                <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                  Name
                </th>
                <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                  Commit
                </th>
                <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                  Status
                </th>
                <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                  Duration
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {runs.map((run) => (
                <tr key={run.id} className="hover:bg-surface-hover transition-colors">
                  <td className="px-4 py-3 text-sm text-mono text-slate-600">
                    {run.id}
                  </td>
                  <td className="px-4 py-3 text-sm font-medium text-slate-900">
                    {run.name}
                  </td>
                  <td className="px-4 py-3 text-sm text-mono text-slate-600">
                    {run.commit}
                  </td>
                  <td className="px-4 py-3">
                    <span className={statusBadgeClass(run.status)}>
                      {statusLabel(run.status)}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-sm text-mono text-slate-600">
                    {run.duration}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between text-sm text-slate-500 mt-4">
          <span>Showing {runs.length} of {runs.length} run{runs.length !== 1 ? 's' : ''}</span>
          <div className="flex gap-2">
            <button className="button button-ghost button-sm">All</button>
            <button className="button button-ghost button-sm">Failed</button>
            <button className="button button-ghost button-sm">Running</button>
          </div>
        </div>
      </section>

      {/* Verification results */}
      {attemptId && verificationData.length > 0 && (
        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-slate-900">Verification results</h2>
            <span className="badge badge-default">
              {verificationData.length} check{verificationData.length !== 1 ? 's' : ''}
            </span>
          </div>
          <div className="card overflow-hidden">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-border-default bg-surface-hover">
                  <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                    Check type
                  </th>
                  <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                    Command
                  </th>
                  <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                    Status
                  </th>
                  <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                    Exit code
                  </th>
                  <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider">
                    Duration
                  </th>
                  <th className="px-4 py-3 text-xs font-medium text-slate-500 uppercase tracking-wider text-right">
                    Required
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {verificationData.map((check) => (
                  <tr key={check.id} className="hover:bg-surface-hover transition-colors">
                    <td className="px-4 py-3 text-sm text-slate-600 text-mono">
                      {check.check_type}
                    </td>
                    <td className="px-4 py-3 text-sm text-mono text-slate-600">
                      {check.command}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`badge ${
                          check.status === 'passed'
                            ? 'badge-success'
                            : check.status === 'failed'
                              ? 'badge-danger'
                              : check.status === 'running'
                                ? 'badge-accent'
                                : 'badge-default'
                        }`}
                      >
                        {check.status.charAt(0).toUpperCase() + check.status.slice(1)}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-sm text-mono text-slate-600">
                      {check.exit_code ?? '—'}
                    </td>
                    <td className="px-4 py-3 text-sm text-mono text-slate-600">
                      {check.duration !== null ? `${check.duration}ms` : '—'}
                    </td>
                    <td className="px-4 py-3 text-sm text-mono text-slate-600 text-right">
                      {check.required ? 'Yes' : 'No'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Verification stats */}
          <section className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            {verificationStats.map((stat) => (
              <div key={stat.label} className="card p-5">
                <p className="text-slate-500 text-xs uppercase tracking-wider">
                  {stat.label}
                </p>
                <p className={`text-3xl font-semibold mt-1 font-mono ${stat.variant === 'success' ? 'text-[#25E2A8]' : stat.variant === 'danger' ? 'text-[#fb540c]' : stat.variant === 'accent' ? 'text-[#687FF5]' : 'text-slate-900'}`}>
                  {stat.value}
                </p>
              </div>
            ))}
          </section>
        </section>
      )}
    </div>
  );
}
