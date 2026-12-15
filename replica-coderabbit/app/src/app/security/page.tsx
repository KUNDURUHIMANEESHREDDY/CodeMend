"use client";

import Link from "next/link";

export default function SecurityPage() {
  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-4xl font-bold text-text">Security</h1>
            <p className="text-text-muted mt-2">Security scan results and vulnerability findings across your repositories.</p>
          </div>
          <button className="btn-primary">Run security scan</button>
        </div>

        <div className="grid md:grid-cols-4 gap-4 mb-8">
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Critical</p>
            <p className="text-3xl font-bold text-[#FF570A]">2</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">High</p>
            <p className="text-3xl font-bold text-[#FF570A]">5</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Medium</p>
            <p className="text-3xl font-bold text-[#687FF5]">12</p>
          </div>
          <div className="card p-4">
            <p className="text-xs text-text-muted uppercase tracking-wider mb-1">Resolved</p>
            <p className="text-3xl font-bold text-[#25E2A8]">89</p>
          </div>
        </div>

        <div className="card overflow-hidden">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-border text-text-muted">
                <th className="pb-3 pl-3 font-medium">Finding</th>
                <th className="pb-3 font-medium">Severity</th>
                <th className="pb-3 font-medium">Repository</th>
                <th className="pb-3 font-medium">Status</th>
                <th className="pb-3 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {[
                { id: "1", title: "Hardcoded API key in auth module", severity: "critical", repo: "demo-repo", status: "open" },
                { id: "2", title: "SQL injection in user search", severity: "high", repo: "demo-repo", status: "open" },
                { id: "3", title: "Missing rate limiting on login", severity: "high", repo: "frontend", status: "open" },
              ].map((f) => (
                <tr key={f.id} className="border-b border-border/50 hover:bg-surface-elevated/30 transition-colors">
                  <td className="py-3 pl-3 text-text font-medium">
                    <Link href="#" className="hover:text-[#25E2A8] transition-colors">{f.title}</Link>
                  </td>
                  <td className="py-3">
                    <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md text-xs font-medium border ${f.severity === "critical" ? "bg-[#FF570A]/10 text-[#FF570A] border-[#FF570A]" : f.severity === "high" ? "bg-[#FF570A]/10 text-[#FF570A] border-[#FF570A]" : "bg-[#687FF5]/10 text-[#687FF5] border-[#687FF5]"}`}>
                      {f.severity.charAt(0).toUpperCase() + f.severity.slice(1)}
                    </span>
                  </td>
                  <td className="py-3 text-text-muted font-mono">{f.repo}</td>
                  <td className="py-3">
                    <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md text-xs font-medium border ${f.status === "open" ? "bg-[#FF570A]/10 text-[#FF570A] border-[#FF570A]" : "bg-[#25E2A8]/10 text-[#25E2A8] border-[#25E2A8]"}`}>
                      {f.status.charAt(0).toUpperCase() + f.status.slice(1)}
                    </span>
                  </td>
                  <td className="py-3 text-right">
                    <Link href="#" className="text-xs text-[#687FF5] hover:text-[#687FF5] underline decoration-1">View</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
