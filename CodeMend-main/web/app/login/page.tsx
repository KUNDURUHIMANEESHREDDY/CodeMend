'use client';

import * as React from 'react';
import { auth } from '@/lib/api';

export default function LoginPage() {
  const [email, setEmail] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const token = await auth.login({ email, password });
      if (token.access_token) {
        localStorage.setItem('codemend_token', token.access_token);
        localStorage.setItem('codemend_user', JSON.stringify(token.user));
        window.location.href = '/';
      }
    } catch (e) {
      setError(
        e instanceof Error ? e.message : 'Failed to sign in. Please try again.'
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="max-w-md mx-auto py-10">
      <div className="rounded-lg border border-border-default bg-surface-card p-6">
        <div className="text-center mb-6">
          <h1 className="text-xl font-semibold text-slate-900">Sign in</h1>
          <p className="text-sm text-slate-600 mt-1">
            Welcome back. Please enter your credentials to continue.
          </p>
        </div>

        {error && (
          <div className="card p-4 border border-red-200 bg-red-50 text-red-800 text-sm">
            {error}
          </div>
        )}

        <form className="space-y-4" onSubmit={handleSubmit}>
          <div>
            <label
              htmlFor="email"
              className="block text-sm font-medium text-slate-900 mb-1"
            >
              Email address
            </label>
            <input
              id="email"
              name="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={loading}
              className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              placeholder="you@example.com"
            />
          </div>

          <div>
            <label
              htmlFor="password"
              className="block text-sm font-medium text-slate-900 mb-1"
            >
              Password
            </label>
            <input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={loading}
              className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              placeholder="••••••••"
            />
          </div>

          <div className="flex items-center gap-2">
            <input
              id="remember"
              name="remember"
              type="checkbox"
              className="rounded border-border-default text-accent focus:ring-accent"
              disabled={loading}
            />
            <label htmlFor="remember" className="text-sm text-slate-600">
              Remember me
            </label>
          </div>

          <button
            type="submit"
            className="button button-primary w-full"
            disabled={loading}
          >
            {loading ? 'Signing in…' : 'Sign in'}
          </button>
        </form>

        <p className="mt-6 text-center text-sm text-slate-600">
          Don't have an account?{' '}
          <a
            href="/signup"
            className="text-accent hover:text-accent-hover font-medium"
          >
            Create an account
          </a>
        </p>
      </div>
    </div>
  );
}
