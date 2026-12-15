'use client';

import * as React from 'react';
import {
  repositories,
  workspace,
  type WorkspaceFileEntry,
} from '@/lib/api';

interface RepoSummary {
  id: string;
  display_name: string;
  canonical_location: string;
}

export default function CliIdePage() {
  const [repos, setRepos] = React.useState<RepoSummary[]>([]);
  const [repoId, setRepoId] = React.useState<string | null>(null);
  const [files, setFiles] = React.useState<WorkspaceFileEntry[]>([]);
  const [activeFile, setActiveFile] = React.useState<WorkspaceFileEntry | null>(null);
  const [fileContent, setFileContent] = React.useState<string>('');
  const [terminalLines, setTerminalLines] = React.useState<string[]>([]);
  const [terminalAction, setTerminalAction] = React.useState<'status' | 'diff-stat' | 'diff' | 'head'>('status');
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  // Load repositories and select the first one by default.
  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const rs = await repositories.listRepositories();
        if (cancelled) return;
        setRepos(rs);
        if (rs.length > 0) {
          setRepoId(rs[0].id);
        } else {
          setError('No repositories registered. Register a local repository to use the CLI/IDE.');
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Failed to load repositories');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Load the workspace file tree whenever the repository changes.
  React.useEffect(() => {
    if (!repoId) return;
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const tree = await workspace.getTree(repoId);
        if (cancelled) return;
        setFiles(tree.files);
        if (tree.files.length > 0 && !activeFile) {
          setActiveFile(tree.files[0]);
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Failed to load workspace tree');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [repoId, activeFile]);

  // Load the active file's contents whenever it changes.
  React.useEffect(() => {
    if (!repoId || !activeFile) return;
    (async () => {
      try {
        const res = await workspace.readFile(repoId, activeFile.path);
        setFileContent(res.content);
      } catch (e) {
        setFileContent(`// Failed to load ${activeFile.path}: ${e instanceof Error ? e.message : String(e)}`);
      }
    })();
  }, [repoId, activeFile]);

  // Load terminal output for the selected action.
  React.useEffect(() => {
    if (!repoId) return;
    (async () => {
      try {
        const res = await workspace.terminalAction(repoId, terminalAction);
        const stdout = res.stdout ?? '';
        setTerminalLines(stdout ? stdout.split('\n') : ['(no output)']);
      } catch (e) {
        setTerminalLines([`Error: ${e instanceof Error ? e.message : String(e)}`]);
      }
    })();
  }, [repoId, terminalAction]);

  const handleSelectRepo = (repo: RepoSummary) => {
    setRepoId(repo.id);
    setActiveFile(null);
    setFileContent('');
    setFiles([]);
    setTerminalLines([]);
  };

  const handleFileClick = (file: WorkspaceFileEntry) => {
    setActiveFile(file);
  };

  const handleRunTerminal = () => {
    void workspace.terminalAction(repoId!, terminalAction).then((res) => {
      const stdout = res.stdout ?? '';
      setTerminalLines(stdout ? stdout.split('\n') : ['(no output)']);
    });
  };

  const contentLines = fileContent ? fileContent.split('\n') : ['(select a file to view its contents)'];

  if (loading) {
    return (
      <div className="max-w-7xl mx-auto space-y-6 h-full">
        <h1 className="text-2xl font-semibold text-slate-900">CLI / IDE</h1>
        <p className="text-slate-600 mt-1">Loading repository…</p>
      </div>
    );
  }

  if (error && !repoId) {
    return (
      <div className="max-w-7xl mx-auto space-y-6 h-full">
        <h1 className="text-2xl font-semibold text-slate-900">CLI / IDE</h1>
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto space-y-6 h-full">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">CLI / IDE</h1>
          <p className="text-slate-600 mt-1">
            Code review and repair interface
          </p>
        </div>
        <div className="flex gap-2">
          <select
            value={repoId ?? ''}
            onChange={(e) => {
              const repo = repos.find((r) => r.id === e.target.value);
              if (repo) handleSelectRepo(repo);
            }}
            className="border border-border-default rounded px-3 py-1.5 text-sm bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-accent"
          >
            <option value="">Select repository</option>
            {repos.map((r) => (
              <option key={r.id} value={r.id}>
                {r.display_name}
              </option>
            ))}
          </select>
          <button
            className="button button-primary button-sm"
            disabled={!repoId}
            onClick={() => void handleRunTerminal()}
          >
            Run {terminalAction}
          </button>
        </div>
      </div>

      <div className="flex flex-col lg:flex-row gap-6 h-[calc(100vh-200px)]">
        {/* File explorer */}
        <aside className="w-64 flex-shrink-0 card border-r-0">
          <div className="p-3 border-b border-border-default">
            <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
              Explorer
            </span>
          </div>
          <div className="p-2 space-y-1">
            {files.map((f) => (
              <div
                key={f.path}
                onClick={() => handleFileClick(f)}
                className={[
                  'flex items-center gap-2 px-2 py-1.5 rounded-md text-sm cursor-pointer transition-colors',
                  activeFile?.path === f.path
                    ? 'bg-accent text-white'
                    : 'text-slate-600 hover:bg-surface-hover',
                ].join(' ')}
              >
                <span className="text-slate-400">📄</span>
                <span className={activeFile?.path === f.path ? 'font-medium' : 'font-normal'}>
                  {f.path}
                </span>
              </div>
            ))}
            {files.length === 0 && (
              <div className="px-2 py-2 text-xs text-slate-400 italic">No files</div>
            )}
          </div>
        </aside>

        {/* Editor + terminal split */}
        <div className="flex flex-col flex-1 gap-0">
          {/* Editor */}
          <div className="flex-1 flex flex-col card border-t-0 border-l-0 border-r-0">
            <div className="flex items-center justify-between px-3 py-2 border-b border-border-default bg-surface-hover">
              <span className="text-xs font-medium text-slate-600">
                {activeFile ? activeFile.path : 'No file selected'}
              </span>
              <div className="flex gap-1">
                <button className="w-2 h-2 rounded-full bg-red-500" />
                <button className="w-2 h-2 rounded-full bg-yellow-500" />
                <button className="w-2 h-2 rounded-full bg-green-500" />
              </div>
            </div>
            <div className="flex-1 overflow-auto p-4 font-mono text-sm text-slate-800 bg-slate-50 border-0">
              {contentLines.map((line, i) => (
                <div key={i} className="flex items-start gap-3">
                  <span className="w-4 text-right text-slate-400 select-none">
                    {i + 1}
                  </span>
                  <span className="whitespace-pre">{line}</span>
                </div>
              ))}
            </div>
          </div>

          {/* Terminal */}
          <div className="h-96 flex flex-col card border-t border-l-0 border-r-0 border-b-0">
            <div className="flex items-center justify-between px-3 py-2 border-b border-border-default bg-surface-hover">
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium text-slate-600">Terminal</span>
                <select
                  value={terminalAction}
                  onChange={(e) => setTerminalAction(e.target.value as typeof terminalAction)}
                  className="border border-border-default rounded px-2 py-1 text-xs bg-white text-slate-900 focus:outline-none focus:ring-1 focus:ring-accent"
                >
                  <option value="status">status</option>
                  <option value="diff-stat">diff-stat</option>
                  <option value="diff">diff</option>
                  <option value="head">head</option>
                </select>
              </div>
              <button
                className="text-xs text-slate-500 hover:text-slate-900"
                onClick={() => void handleRunTerminal()}
              >
                Refresh
              </button>
            </div>
            <div className="flex-1 overflow-auto p-4 font-mono text-sm text-slate-700 bg-[#0f172a] text-slate-300 border-0 space-y-1">
              {terminalLines.map((line, i) => (
                <div key={i} className="whitespace-pre break-all">
                  {line.startsWith('$ ') ? (
                    <span className="text-accent">{line}</span>
                  ) : line === '' ? (
                    line
                  ) : (
                    <span className="text-slate-400">{line}</span>
                  )}
                </div>
              ))}
            </div>
            <div className="px-4 py-2 border-t border-border-default bg-surface-card">
              <input
                type="text"
                className="w-full bg-transparent border-0 text-sm font-mono text-slate-900 outline-none placeholder-slate-400"
                placeholder="$ "
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
