import Link from 'next/link';
import { repositories, findings } from '@/lib/api';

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
}

interface SequenceCard {
  id: string;
  title: string;
  actor: string;
  action: string;
  description: string;
}

interface WalkthroughStep {
  id: string;
  title: string;
  description: string;
  status: 'pending' | 'in_progress' | 'completed';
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

function walkthroughStatusClass(status: WalkthroughStep['status']) {
  switch (status) {
    case 'completed':
      return 'badge badge-success';
    case 'in_progress':
      return 'badge badge-accent';
    case 'pending':
      return 'badge badge-default';
    default:
      return 'badge badge-default';
  }
}

const SEQUENCE_CARDS: SequenceCard[] = [
  {
    id: 'S-1',
    title: 'Client sends login request',
    actor: 'Client',
    action: 'POST /auth/login',
    description: 'The client submits credentials to the authentication endpoint.',
  },
  {
    id: 'S-2',
    title: 'Middleware validates session',
    actor: 'Auth Middleware',
    action: 'validateSession(token)',
    description: 'Middleware inspects the incoming session token and checks validity.',
  },
  {
    id: 'S-3',
    title: 'Token rotation check',
    actor: 'Session Service',
    action: 'rotateToken()',
    description: 'Service rotates the session token to prevent fixation attacks.',
  },
  {
    id: 'S-4',
    title: 'Issue refreshed token',
    actor: 'Auth Middleware',
    action: 'setSessionCookie(token)',
    description: 'Middleware sets the new session cookie on the response.',
  },
  {
    id: 'S-5',
    title: 'Client receives response',
    actor: 'Client',
    action: '200 OK + Set-Cookie',
    description: 'Client receives the refreshed session and continues authenticated.',
  },
];

function mapApiFindingToFinding(f: {
  id: string;
  title: string;
  severity: string;
  status: string;
  file_path: string;
  start_line: number | null;
  description: string;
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
  };
}

export default async function PrOverviewPage({
  params,
}: {
  params: Promise<{ org: string; repo: string; pr: string }>;
}) {
  // In Next.js 15, params is a Promise.
  const { org, repo, pr } = await params;

  let repositoryName = repo;
  let prTitle = `PR #${pr}`;
  let prStatus = 'open';
  let prAuthor = '';
  let prReviewer = '';
  let prCreated = '';
  let prUpdated = '';
  let prBase = 'main';
  let prHead = 'feature/unknown';
  let findingsData: Finding[] = [];
  let scanId: string | null = null;
  let scanStatus: string | null = null;

  try {
    // GET /repositories — find the repository matching org/repo
    const repos = await repositories.listRepositories();
    const repository = repos.find(
      (r) =>
        r.display_name === repo ||
        r.canonical_location?.includes(`${org}/${repo}`) ||
        r.canonical_location?.includes(repo)
    );

    if (repository) {
      repositoryName = repository.display_name;
      prBase = repository.default_branch ?? 'main';

      // GET /repositories/{id}/findings — fetch findings for this repository
      const apiFindings = await findings.listFindings(repository.id);
      findingsData = apiFindings.map(mapApiFindingToFinding);
    }
  } catch (error) {
    console.error('Failed to load PR overview data:', error);
    // Fall through with empty/fallback data so the page still renders
  }

  // Derive walkthrough steps from actual findings state
  const openCriticalHigh = findingsData.filter(
    (f) => (f.severity === 'critical' || f.severity === 'high') && f.status === 'open'
  );
  const hasFixed = findingsData.some((f) => f.status === 'fixed');

  const walkthrough: WalkthroughStep[] = [
    {
      id: 'W-1',
      title: 'Review critical findings',
      description: 'Address critical and high severity findings first.',
      status: openCriticalHigh.length > 0 ? 'in_progress' : 'completed',
    },
    {
      id: 'W-2',
      title: 'Verify fixed findings',
      description: 'Confirm fixes are applied and tested.',
      status: hasFixed ? 'in_progress' : 'pending',
    },
    {
      id: 'W-3',
      title: 'Re-run security scan',
      description: 'Trigger a fresh scan of the branch after fixes land.',
      status: 'pending',
    },
    {
      id: 'W-4',
      title: 'Request review and merge',
      description: 'Assign reviewer and merge once all critical/high findings are resolved.',
      status: 'pending',
    },
  ];

  const openFindingsCount = findingsData.filter((f) => f.status === 'open').length;
  const completedSteps = walkthrough.filter((s) => s.status === 'completed').length;

  return (
    <div className="max-w-6xl mx-auto space-y-10">
      {/* PR Header */}
      <section className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
          <div>
            <Link
              href={`/${org}/${repo}`}
              className="text-sm text-slate-600 hover:text-accent transition-colors"
            >
              {org} / {repo}
            </Link>
            <span className="text-xs text-slate-400"> › PR #{pr}</span>
            <h1 className="text-2xl font-semibold text-slate-900 mt-1 tracking-tight">
              {prTitle}
            </h1>
          </div>
          <div className="flex flex-wrap gap-2">
            <span className="badge badge-accent">{prStatus}</span>
            <span className="badge badge-default">type: security</span>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 text-sm">
          <div className="card p-3">
            <p className="text-slate-500 text-xs uppercase tracking-wider">Author</p>
            <p className="text-slate-900 font-medium">{prAuthor || '—'}</p>
          </div>
          <div className="card p-3">
            <p className="text-slate-500 text-xs uppercase tracking-wider">Reviewer</p>
            <p className="text-slate-900 font-medium">{prReviewer || '—'}</p>
          </div>
          <div className="card p-3">
            <p className="text-slate-500 text-xs uppercase tracking-wider">Created</p>
            <p className="text-slate-900 font-medium">{prCreated || '—'}</p>
          </div>
          <div className="card p-3">
            <p className="text-slate-500 text-xs uppercase tracking-wider">Updated</p>
            <p className="text-slate-900 font-medium">{prUpdated || '—'}</p>
          </div>
        </div>

        <div className="flex gap-3">
          <button className="button button-primary">
            View on GitHub
          </button>
          <button className="button button-secondary">Re-run checks</button>
          <button className="button button-ghost">Copy link</button>
        </div>
      </section>

      {/* Stats row */}
      <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="card p-5">
          <p className="text-slate-500 text-xs uppercase tracking-wider">Findings</p>
          <p className="text-2xl font-semibold text-slate-900 mt-1">
            {findingsData.length}
          </p>
          <p className="text-xs text-slate-500 mt-2">
            {openFindingsCount} open
          </p>
        </div>
        <div className="card p-5">
          <p className="text-slate-500 text-xs uppercase tracking-wider">Walkthrough</p>
          <p className="text-2xl font-semibold text-slate-900 mt-1">
            {Math.round((completedSteps / walkthrough.length) * 100)}%
          </p>
          <p className="text-xs text-slate-500 mt-2">
            {completedSteps} of {walkthrough.length} steps
          </p>
        </div>
        <div className="card p-5">
          <p className="text-slate-500 text-xs uppercase tracking-wider">Branches</p>
          <p className="text-sm font-mono text-slate-900 mt-1 break-all">
            {prHead} → {prBase}
          </p>
        </div>
      </section>

      {/* Findings List */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">Findings</h2>
          <span className="badge badge-default">
            {openFindingsCount} open
          </span>
        </div>
        <div className="space-y-3">
          {findingsData.length === 0 ? (
            <div className="card p-4 text-center text-slate-500">
              No findings returned from the API.
            </div>
          ) : (
            findingsData.map((finding) => (
              <div key={finding.id} className="card p-4">
                <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
                  <div className="flex-1 space-y-2">
                    <div className="flex items-center gap-2">
                      <span className={severityBadgeClass(finding.severity)}>
                        {severityLabel(finding.severity)}
                      </span>
                      <span className={statusBadgeClass(finding.status)}>
                        {finding.status.charAt(0).toUpperCase() + finding.status.slice(1)}
                      </span>
                    </div>
                    <h3 className="text-sm font-semibold text-slate-900">
                      {finding.title}
                    </h3>
                    <p className="text-sm text-slate-600">{finding.description}</p>
                    <div className="flex items-center gap-3 text-xs text-slate-500">
                      <span className="text-mono">
                        {finding.file}:{finding.line}
                      </span>
                    </div>
                  </div>
                  <details className="flex flex-col gap-2">
                    <summary className="cursor-pointer text-sm text-accent hover:text-accent-hover underline-offset-4">
                      Show suggestion
                    </summary>
                    <div className="card p-3 border border-border-subtle bg-surface-hover">
                      <div className="flex justify-between items-start mb-2">
                        <span className="text-[10px] text-slate-400 uppercase tracking-wider font-mono">
                          {finding.language || 'text'}
                        </span>
                      </div>
                      <pre className="text-mono text-sm text-slate-700 overflow-x-auto whitespace-pre break-all p-0 m-0 border-0 bg-transparent">
                        {finding.suggestion || 'No suggestion available.'}
                      </pre>
                    </div>
                  </details>
                </div>
              </div>
            ))
          )}
        </div>
      </section>

      {/* Walkthrough */}
      <section className="space-y-3">
        <h2 className="text-lg font-semibold text-slate-900">Walkthrough</h2>
        <div className="space-y-3">
          {walkthrough.map((step) => (
            <div key={step.id} className="card p-4">
              <div className="flex items-center justify-between gap-3">
                <div className="flex-1">
                  <h3 className="text-sm font-semibold text-slate-900">{step.title}</h3>
                  <p className="text-sm text-slate-600 mt-1">{step.description}</p>
                </div>
                <span className={walkthroughStatusClass(step.status)}>
                  {step.status.charAt(0).toUpperCase() + step.status.slice(1)}
                </span>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Sequence Diagram Cards */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">Sequence Diagram</h2>
          <span className="badge badge-accent">{SEQUENCE_CARDS.length} steps</span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {SEQUENCE_CARDS.map((card) => (
            <div key={card.id} className="card p-4">
              <div className="flex items-start gap-3">
                <div className="shrink-0 w-8 h-8 rounded-lg bg-accent flex items-center justify-center text-white font-bold text-xs flex-shrink-0">
                  {card.id.replace('S-', '')}
                </div>
                <div className="flex-1">
                  <h3 className="text-sm font-semibold text-slate-900">{card.title}</h3>
                  <p className="text-xs text-slate-600 mt-1">{card.description}</p>
                  <div className="mt-3 flex items-center gap-1 text-xs text-slate-500">
                    <span className="font-mono">{card.actor}</span>
                    <span className="text-slate-400">→</span>
                    <span className="font-mono">{card.action}</span>
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
