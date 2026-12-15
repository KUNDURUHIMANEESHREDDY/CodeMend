'use client';

import * as React from 'react';
import { workspace, type Challenge } from '@/lib/api';

interface Article {
  id: string;
  title: string;
  excerpt: string;
  category: string;
  author: string;
  updated: string;
  readTime: string;
  tags: string[];
}

interface Category {
  id: string;
  label: string;
  count: number;
}

const categories: Category[] = [
  { id: 'all', label: 'All', count: 8 },
  { id: 'getting-started', label: 'Getting started', count: 2 },
  { id: 'security', label: 'Security', count: 2 },
  { id: 'ci-cd', label: 'CI/CD', count: 2 },
  { id: 'reference', label: 'Reference', count: 2 },
];

const categoryColor = (category: string) => {
  switch (category) {
    case 'Getting started': return 'bg-[#25E2A8]/10 text-[#0f172a]';
    case 'Security': return 'bg-[#fb540c]/10 text-[#fb540c]';
    case 'CI/CD': return 'bg-[#687FF5]/10 text-[#687FF5]';
    case 'Reference': return 'bg-slate-100 text-slate-600';
    default: return 'bg-slate-100 text-slate-600';
  }
};

const severityTag = (severity: string) => {
  switch (severity) {
    case 'critical': return 'bg-[#fb540c]/10 text-[#fb540c]';
    case 'high': return 'bg-[#fb540c]/20 text-[#fb540c]';
    case 'medium': return 'bg-[#687FF5]/10 text-[#687FF5]';
    case 'low': return 'bg-[#25E2A8]/10 text-[#0f172a]';
    default: return 'bg-slate-100 text-slate-600';
  }
};

const severityLabel = (severity: string) => {
  switch (severity) {
    case 'critical': return 'Critical';
    case 'high': return 'High';
    case 'medium': return 'Medium';
    case 'low': return 'Low';
    default: return severity.charAt(0).toUpperCase() + severity.slice(1);
  }
};

export default function KnowledgeBasePage() {
  const [articles, setArticles] = React.useState<Article[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  // Wire articles to GET /workspace/security/challenge-catalog.
  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        setError(null);
        const catalog = await workspace.getChallengeCatalog();
        if (cancelled) return;

        const loaded: Article[] = catalog.challenges.map((c: Challenge) => ({
          id: c.id,
          title: c.label,
          excerpt: c.description,
          category: c.category,
          author: 'Security team',
          updated: 'Recent',
          readTime: '5 min read',
          tags: [severityLabel(c.severity), c.category],
        }));

        if (cancelled) return;
        setArticles(loaded);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load articles');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return (
      <div className="max-w-6xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">Knowledge base</h1>
            <p className="text-slate-600 mt-1">
              Guides, tutorials, and reference for CodeMend code review and repair.
            </p>
          </div>
          <button className="button button-primary">New article</button>
        </div>
        <p className="text-slate-600">Loading articles…</p>
      </div>
    );
  }

  if (error && articles.length === 0) {
    return (
      <div className="max-w-6xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">Knowledge base</h1>
            <p className="text-slate-600 mt-1">
              Guides, tutorials, and reference for CodeMend code review and repair.
            </p>
          </div>
          <button className="button button-primary">New article</button>
        </div>
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      </div>
    );
  }

  const filteredArticles =
    articles.filter((a) => a.category === 'Security');

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Knowledge base</h1>
          <p className="text-slate-600 mt-1">
            Guides, tutorials, and reference for CodeMend code review and repair.
          </p>
        </div>
        <button className="button button-primary">New article</button>
      </div>

      {error && articles.length > 0 && (
        <div className="card p-4 border border-red-200 bg-red-50 text-red-800">
          {error}
        </div>
      )}

      {articles.length === 0 && (
        <div className="card p-4">
          <p className="text-slate-600">
            No articles found. Make sure the security challenge catalog is
            available.
          </p>
        </div>
      )}

      {/* Category filter */}
      <div className="card p-4">
        <div className="flex gap-2 overflow-x-auto pb-2">
          {categories.map((c) => (
            <button
              key={c.id}
              className={`px-3 py-1.5 rounded-full text-sm font-medium border border-border-default transition-colors ${
                c.id === 'all'
                  ? 'bg-accent text-white border-accent'
                  : 'bg-surface-card text-slate-600 hover:bg-surface-hover'
              }`}
            >
              {c.label} <span className="text-slate-400">{c.count}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Articles grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {filteredArticles.map((article) => (
          <section key={article.id} className="card p-4 flex flex-col">
            <div className="flex items-center justify-between mb-3">
              <span className={['text-xs font-medium px-2 py-0.5 rounded', categoryColor(article.category)].join(' ')}>
                {article.category}
              </span>
              <span className={['text-xs font-medium px-2 py-0.5 rounded', severityTag(article.tags[0])].join(' ')}>
                {article.tags[0]}
              </span>
            </div>
            <h3 className="text-sm font-medium text-slate-900 mb-1 line-clamp-2">{article.title}</h3>
            <p className="text-sm text-slate-600 mb-3 flex-1">{article.excerpt}</p>
            <div className="flex flex-wrap gap-1 mb-3">
              {article.tags.map((tag) => (
                <span
                  key={tag}
                  className="text-xs font-medium px-2 py-0.5 rounded bg-slate-100 text-slate-500"
                >
                  {tag}
                </span>
              ))}
            </div>
            <div className="flex items-center justify-between text-xs text-slate-500 font-mono mt-auto pt-3 border-t border-border-default">
              <span>{article.author}</span>
              <span>{article.readTime}</span>
            </div>
          </section>
        ))}
        {filteredArticles.length === 0 && (
          <div className="col-span-3 p-4 text-slate-500 text-xs text-center">
            No security articles available.
          </div>
        )}
      </div>
    </div>
  );
}
