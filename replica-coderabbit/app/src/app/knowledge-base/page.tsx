import Link from "next/link";

export default function KnowledgeBasePage() {
  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-4xl font-bold text-text">Knowledge base</h1>
            <p className="text-text-muted mt-2">Learn how PullWise reviews code, triages findings, and integrates with your workflow.</p>
          </div>
          <Link href="#" className="btn-secondary">
            Request feature
          </Link>
        </div>

        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
          {[
            { title: "Getting started", desc: "Set up PullWise with your GitHub repository in minutes.", icon: "🚀" },
            { title: "Review configuration", desc: "Customize review rules, severity thresholds, and auto-approvals.", icon: "⚙️" },
            { title: "Triage workflow", desc: "Manage review queues, labels, and team assignments.", icon: "📋" },
            { title: "Verify tests", desc: "Generate and run AI-powered tests from PR diffs.", icon: "🧪" },
            { title: "CI/CD integration", desc: "Connect PullWise to your CI pipelines for gated merges.", icon: "🔗" },
            { title: "Security scanning", desc: "Detect vulnerabilities and secrets in your codebase.", icon: "🛡️" },
          ].map((item) => (
            <div key={item.title} className="card p-5 hover:bg-surface-elevated/30 transition-colors cursor-pointer group">
              <div className="text-2xl mb-3">{item.icon}</div>
              <h3 className="text-lg font-bold text-text mb-2 group-hover:text-[#25E2A8] transition-colors">{item.title}</h3>
              <p className="text-text-muted text-sm">{item.desc}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
