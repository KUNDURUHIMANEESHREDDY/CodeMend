import Link from 'next/link';
import { scans, ScanResponse, ScannerExecution, ApiError } from '@/lib/api';

interface PipelineJob {
  id: string;
  name: string;
  status: 'passed' | 'failed' | 'running' | 'pending' | 'skipped';
  duration: string;
}

interface Pipeline {
  id: string;
  name: string;
  status: 'passed' | 'failed' | 'running' | 'pending';
  branch: string;
  commit: string;
  author: string;
  triggered: string;
  duration: string;
  jobs: PipelineJob[];
}

function statusBadgeClass(status: Pipeline['status'] | PipelineJob['status']) {
  switch (status) {
    case 'passed':
      return 'badge badge-success';
    case 'failed':
      return 'badge badge-danger';
    case 'running':
      return 'badge badge-accent';
    case 'pending':
      return 'badge badge-default';
    case 'skipped':
      return 'badge badge-default';
    default:
      return 'badge badge-default';
  }
}

function statusLabel(status: string) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function mapExecutionStatus(status: string): PipelineJob['status'] {
  switch (status) {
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
    case 'skipped':
      return 'skipped';
    default:
      return 'pending';
  }
}

function mapScanStatus(status: string): Pipeline['status'] {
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

function formatDuration(ms: number | null): string {
  if (ms === null) return '—';
  const totalSeconds = Math.floor(ms / 1000);
  if (totalSeconds < 60) return `${totalSeconds}s`;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}m ${seconds.toString().padStart(2, '0')}s`;
}

export default async function CiPage({
  searchParams,
}: {
  searchParams: { scan_id?: string };
}) {
  const scanId = searchParams.scan_id;

  let scanData: ScanResponse | null = null;
  let executions: ScannerExecution[] = [];
  let error: string | null = null;
  let loading = true;

  try {
    const scanPromise = scanId ? scans.getScan(scanId) : Promise.resolve(null as ScanResponse | null);
    const executionsPromise = scanId
      ? scans.listScannerExecutions(scanId)
      : Promise.resolve([] as ScannerExecution[]);

    const [scanResult, executionsResult] = await Promise.all([scanPromise, executionsPromise]);

    scanData = scanResult ?? null;
    executions = executionsResult;
  } catch (err) {
    const apiErr = err as ApiError;
    error =
      apiErr.body &&
      typeof apiErr.body === 'object' &&
      'message' in apiErr.body
        ? (apiErr.body as { message?: string }).message ?? apiErr.message
        : apiErr.message;
    console.error('Failed to load CI data:', err);
  } finally {
    loading = false;
  }

  const pipelines: Pipeline[] = scanData
    ? [
        {
          id: scanData.id,
          name: `Scan — ${scanData.repository_id}`,
          status: mapScanStatus(scanData.status),
          branch: 'main',
          commit: scanData.base_commit_sha,
          author: 'system',
          triggered: '—',
          duration: '—',
          jobs: executions.map((exec) => ({
            id: exec.id,
            name: exec.scanner,
            status: mapExecutionStatus(exec.status),
            duration: formatDuration(exec.duration),
          })),
        },
      ]
    : [];

  const passed = pipelines.filter((p) => p.status === 'passed').length;
  const failed = pipelines.filter((p) => p.status === 'failed').length;
  const running = pipelines.filter((p) => p.status === 'running').length;
  const pending = pipelines.filter((p) => p.status === 'pending').length;

  if (loading || (!scanData && !error && !scanId)) {
    return (
      <div className="max-w-6xl mx-auto space-y-10">
        <section className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">CI pipelines</h1>
            <p className="text-slate-600 mt-1">
              Continuous integration pipelines for repositories and pull requests.
            </p>
          </div>
          <div className="flex gap-3">
            <Link href="/" className="button button-primary inline-flex items-center gap-2">
              ← Back to overview
            </Link>
            <button className="button button-ghost">Refresh</button>
          </div>
        </section>

        {scanId ? (
          <div className="card p-8 text-center">
            <p className="text-slate-600">Loading CI pipeline data...</p>
          </div>
        ) : (
          <div className="card p-8 text-center">
            <h2 className="text-lg font-semibold text-slate-900 mb-4">Select a scan to view CI data</h2>
            <p className="text-slate-600 mb-4">
              Use a scan ID to view real pipeline and job statuses from scanner executions.
            </p>
            <div className="flex justify-center">
              <input
                type="text"
                placeholder="scan_id"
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
            <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">CI pipelines</h1>
            <p className="text-slate-600 mt-1">
              Continuous integration pipelines for repositories and pull requests.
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
          <h2 className="text-lg font-semibold text-slate-900">Error loading CI data</h2>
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
          <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">CI pipelines</h1>
          <p className="text-slate-600 mt-1">
            Continuous integration pipelines for repositories and pull requests.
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
        <div className="card p-5">
          <p className="text-slate-500 text-xs uppercase tracking-wider">Total pipelines</p>
          <p className="text-3xl font-semibold mt-1 font-mono text-slate-900">
            {pipelines.length}
          </p>
        </div>
        <div className="card p-5">
          <p className="text-slate-500 text-xs uppercase tracking-wider">Passed</p>
          <p className="text-3xl font-semibold mt-1 font-mono text-[#25E2A8]">{passed}</p>
        </div>
        <div className="card p-5">
          <p className="text-slate-500 text-xs uppercase tracking-wider">Failed</p>
          <p className="text-3xl font-semibold mt-1 font-mono text-[#fb540c]">{failed}</p>
        </div>
        <div className="card p-5">
          <p className="text-slate-500 text-xs uppercase tracking-wider">Running</p>
          <p className="text-3xl font-semibold mt-1 font-mono text-[#687FF5]">{running}</p>
        </div>
        <div className="card p-5">
          <p className="text-slate-500 text-xs uppercase tracking-wider">Pending</p>
          <p className="text-3xl font-semibold mt-1 font-mono text-slate-900">{pending}</p>
        </div>
      </section>

      {/* Pipelines list */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">Recent pipelines</h2>
          <span className="badge badge-default">
            {pipelines.length} pipeline{pipelines.length !== 1 ? 's' : ''}
          </span>
        </div>
        <div className="space-y-3">
          {pipelines.map((pipeline) => (
            <div key={pipeline.id} className="card p-4">
              <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
                <div className="flex-1 space-y-2">
                  <div className="flex items-center gap-2">
                    <Link
                      href={`/ci/${pipeline.id}`}
                      className="text-sm font-semibold text-slate-900 hover:text-accent transition-colors"
                    >
                      {pipeline.name}
                    </Link>
                    <span className={statusBadgeClass(pipeline.status)}>
                      {statusLabel(pipeline.status)}
                    </span>
                  </div>
                  <div className="flex items-center gap-3 text-xs text-slate-500 text-mono">
                    <span>{pipeline.branch}</span>
                    <span>•</span>
                    <span>{pipeline.commit}</span>
                    <span>•</span>
                    <span>{pipeline.author}</span>
                  </div>
                  <div className="flex items-center gap-3 text-xs text-slate-500">
                    <span>{pipeline.triggered}</span>
                    <span>•</span>
                    <span>{pipeline.duration}</span>
                  </div>
                </div>
                <div className="flex flex-col gap-2">
                  <Link
                    href={`/ci/${pipeline.id}`}
                    className="button button-ghost button-sm text-slate-600"
                  >
                    View details
                  </Link>
                </div>
              </div>

              {/* Jobs mini-table */}
              <div className="mt-4 border-t border-border-subtle pt-3">
                <h4 className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-2">
                  Jobs
                </h4>
                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-2">
                  {pipeline.jobs.map((job) => (
                    <div
                      key={job.id}
                      className="flex items-center gap-2 px-3 py-2 rounded-lg border border-border-subtle bg-surface-hover text-sm"
                    >
                      <span className="text-slate-600 font-medium">{job.name}</span>
                      <span className={`${statusBadgeClass(job.status)} text-[10px] px-2 py-0.5`}>
                        {statusLabel(job.status)}
                      </span>
                      <span className="text-mono text-slate-400">{job.duration}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
