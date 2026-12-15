import Link from "next/link";

type Stack = {
  id: string;
  name: string;
  repo: string;
  prs: number;
  status: "merging" | "ready" | "blocked";
  merged_prs: number;
};

type StackPR = {
  id: string;
  number: number;
  title: string;
  status: "approved" | "changes_requested" | "pending";
  findings: number;
};

const stacks: Stack[] = [
  { id: "1", name: "Authentication stack", repo: "demo-repo", prs: 4, status: "ready", merged_prs: 1 },
  { id: "2", name: "API refactor", repo: "frontend", prs: 3, status: "merging", merged_prs: 2 },
];

const STATUS_COLOR: Record<string, string> = {
  ready: "#25E2A8",
  merging: "#687FF5",
  blocked: "#FF570A",
};

export default function StacksPage() {
  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-4xl font-bold text-text">Stacks</h1>
            <p className="text-text-muted mt-2">Group related PRs and merge them as a unit.</p>
          </div>
          <button className="btn-primary">New stack</button>
        </div>

        <div className="grid md:grid-cols-1 lg:grid-cols-2 gap-4">
          {stacks.map((stack) => (
            <div key={stack.id} className="card p-5">
              <div className="flex items-start justify-between mb-4">
                <div>
                  <h2 className="text-lg font-bold text-text">{stack.name}</h2>
                  <p className="text-sm text-text-muted">{stack.repo}</p>
                </div>
                <span
                  className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md text-xs font-medium border"
                  style={{ borderColor: STATUS_COLOR[stack.status], color: STATUS_COLOR[stack.status], backgroundColor: `${STATUS_COLOR[stack.status]}15` }}
                >
                  {stack.status.charAt(0).toUpperCase() + stack.status.slice(1)}
                </span>
              </div>
              <div className="grid md:grid-cols-3 gap-3 mb-4">
                <div className="p-3 rounded-md bg-surface-elevated">
                  <p className="text-xs text-text-muted mb-1">PRs</p>
                  <p className="text-xl font-bold text-text">{stack.prs}</p>
                </div>
                <div className="p-3 rounded-md bg-surface-elevated">
                  <p className="text-xs text-text-muted mb-1">Merged</p>
                  <p className="text-xl font-bold text-[#25E2A8]">{stack.merged_prs}</p>
                </div>
                <div className="p-3 rounded-md bg-surface-elevated">
                  <p className="text-xs text-text-muted mb-1">Pending</p>
                  <p className="text-xl font-bold text-text">{stack.prs - stack.merged_prs}</p>
                </div>
              </div>
              <div className="flex gap-2">
                <Link href={`/stacks/${stack.id}`} className="flex-1 btn-sm btn-secondary text-center">
                  View stack
                </Link>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
