export default function CLIIDE() {
  return (
    <div className="min-h-screen bg-bg text-text p-6">
      <div className="max-w-4xl mx-auto">
        <h1 className="text-4xl font-bold text-text mb-2">CLI / IDE</h1>
        <p className="text-text-muted mb-10">
          Review code from your terminal or editor. Install the PullWise CLI,
          VS Code extension, or JetBrains plugin, then run reviews where you
          work.
        </p>

        <section className="mb-10">
          <h2 className="text-lg font-bold text-text mb-6">Install</h2>
          <div className="grid md:grid-cols-3 gap-6">
            <div className="card p-4">
              <div className="flex items-center gap-2 mb-4">
                <h3 className="text-sm font-medium text-text">PullWise CLI</h3>
                <span className="badge badge-info text-xs">npm package</span>
              </div>
              <pre className="bg-surface-elevated p-4 rounded-md font-mono text-xs overflow-x-auto mb-4">
                {`npm install -g pullwise-cli
pullwise login
pullwise review https://github.com/acme/demo-repo/pull/1`}
              </pre>
              <p className="text-xs text-text-muted mb-5">
                Run reviews locally before pushing, straight from your terminal.
              </p>
              <a href="/docs/cli" className="btn btn-primary btn-sm">
                CLI docs
              </a>
            </div>

            <div className="card p-4">
              <div className="flex items-center gap-2 mb-4">
                <h3 className="text-sm font-medium text-text">VS Code extension</h3>
                <span className="badge badge-info text-xs">VS Code Marketplace</span>
              </div>
              <pre className="bg-surface-elevated p-4 rounded-md font-mono text-xs overflow-x-auto mb-4">
                {`code --install-extension pullwise.vscode-extension`}
              </pre>
              <p className="text-xs text-text-muted mb-5">
                See findings inline in your editor with in-editor review
                comments and fix suggestions.
              </p>
              <a
                href="https://marketplace.visualstudio.com/items?itemName=pullwise.vscode-extension"
                target="_blank"
                rel="noopener noreferrer"
                className="btn btn-primary btn-sm"
              >
                Install from marketplace
              </a>
            </div>

            <div className="card p-4">
              <div className="flex items-center gap-2 mb-4">
                <h3 className="text-sm font-medium text-text">JetBrains plugin</h3>
                <span className="badge badge-info text-xs">JetBrains Marketplace</span>
              </div>
              <p className="text-xs text-text-muted mb-5">
                Review findings inside IntelliJ IDEA, PyCharm, WebStorm, GoLand
                and other JetBrains IDEs. Install via IDE settings → Plugins →
                PullWise.
              </p>
              <a
                href="https://plugins.jetbrains.com/plugin/21000-pullwise"
                target="_blank"
                rel="noopener noreferrer"
                className="btn btn-primary btn-sm"
              >
                Install from marketplace
              </a>
            </div>
          </div>
        </section>

        <section className="mb-10">
          <h2 className="text-lg font-bold text-text mb-6">Review metrics</h2>
          <p className="text-text-muted mb-6">
            Reviews submitted from your IDE and CLI are tracked separately so
            you can see which surfaces your team reviews from most.
          </p>
          <div className="grid md:grid-cols-3 gap-6">
            <div className="card p-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-xs text-text-muted uppercase tracking-wider mb-1">
                    IDE reviews
                  </p>
                  <p className="text-3xl font-bold text-text">42</p>
                  <p className="text-xs text-[#25E2A8]">
                    ▲ +12 vs last week
                  </p>
                </div>
                <div className="w-10 h-10 rounded-md bg-[#FF570A]/10 flex items-center justify-center text-[#FF570A]">
                  <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 20l4-16m4 4l4 4-4 4M6 16l-4-4 4-4" />
                  </svg>
                </div>
              </div>
            </div>
            <div className="card p-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-xs text-text-muted uppercase tracking-wider mb-1">
                    CLI reviews
                  </p>
                  <p className="text-3xl font-bold text-text">28</p>
                  <p className="text-xs text-[#25E2A8]">
                    ▲ +5 vs last week
                  </p>
                </div>
                <div className="w-10 h-10 rounded-md bg-[#FF570A]/10 flex items-center justify-center text-[#FF570A]">
                  <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M18.364 5.636l-3.536 3.536m0 5.656l3.536 3.536M9.172 9.172L5.636 5.636m3.536 9.192l-3.536 3.536M21 12a9 9 0 11-18 0 9 9 0 0118 0zm-5 0a4 4 0 11-8 0 4 4 0 018 0z" />
                  </svg>
                </div>
              </div>
            </div>
            <div className="card p-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-xs text-text-muted uppercase tracking-wider mb-1">
                    Total local reviews
                  </p>
                  <p className="text-3xl font-bold text-text">70</p>
                  <p className="text-xs text-text-muted">
                    IDE + CLI combined
                  </p>
                </div>
                <div className="w-10 h-10 rounded-md bg-surface-elevated flex items-center justify-center">
                  <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                  </svg>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section>
          <h2 className="text-lg font-bold text-text mb-6">Command reference</h2>
          <div className="card">
            <table className="w-full text-left border-collapse border border-border">
              <thead>
                <tr className="border-b border-border">
                  <th className="border-b border-border p-3 text-xs font-medium text-text-muted">
                    Command
                  </th>
                  <th className="border-b border-border p-3 text-xs font-medium text-text-muted">
                    Description
                  </th>
                  <th className="border-b border-border p-3 text-xs font-medium text-text-muted">
                    Example
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-border">
                  <td className="p-3 font-mono text-xs">
                    <code>pullwise login</code>
                  </td>
                  <td className="p-3 text-xs text-text-muted">
                    Authenticate with PullWise (opens a browser flow).
                  </td>
                  <td className="p-3 font-mono text-xs">pullwise login</td>
                </tr>
                <tr className="border-b border-border">
                  <td className="p-3 font-mono text-xs">
                    <code>pullwise review</code>
                  </td>
                  <td className="p-3 text-xs text-text-muted">
                    Review a pull request and post findings as comments.
                  </td>
                  <td className="p-3 font-mono text-xs">
                    pullwise review &lt;pr-url&gt;
                  </td>
                </tr>
                <tr className="border-b border-border">
                  <td className="p-3 font-mono text-xs">
                    <code>pullwise review --org --repo --pr</code>
                  </td>
                  <td className="p-3 text-xs text-text-muted">
                    Review by organization, repository, and PR number.
                  </td>
                  <td className="p-3 font-mono text-xs">
                    pullwise review --org acme --repo demo-repo --pr 1
                  </td>
                </tr>
                <tr className="border-b border-border">
                  <td className="p-3 font-mono text-xs">
                    <code>pullwise config</code>
                  </td>
                  <td className="p-3 text-xs text-text-muted">
                    Show or edit the repository review configuration.
                  </td>
                  <td className="p-3 font-mono text-xs">
                    pullwise config --edit
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
