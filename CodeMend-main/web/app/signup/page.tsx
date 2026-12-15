'use client';

import * as React from 'react';
import { auth } from '@/lib/api';

export default function SignupPage() {
  const [name, setName] = React.useState('');
  const [email, setEmail] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [confirmPassword, setConfirmPassword] = React.useState('');
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      const token = await auth.signup({ name, email, password });
      if (token.access_token) {
        localStorage.setItem('codemend_token', token.access_token);
        localStorage.setItem('codemend_user', JSON.stringify(token.user));
        window.location.href = '/';
      }
    } catch (e) {
      setError(
        e instanceof Error ? e.message : 'Failed to create account. Please try again.'
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="max-w-md mx-auto py-10">
      <div className="rounded-lg border border-border-default bg-surface-card p-6">
        <div className="text-center mb-6">
          <h1 className="text-xl font-semibold text-slate-900">Create account</h1>
          <p className="text-sm text-slate-600 mt-1">
            Join CodeMend today. It only takes a minute.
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
              htmlFor="name"
              className="block text-sm font-medium text-slate-900 mb-1"
            >
              Full name
            </label>
            <input
              id="name"
              name="name"
              type="text"
              autoComplete="name"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={loading}
              className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              placeholder="Jane Doe"
            />
          </div>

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
              autoComplete="new-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={loading}
              className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              placeholder="••••••••"
            />
          </div>

          <div>
            <label
              htmlFor="confirmPassword"
              className="block text-sm font-medium text-slate-900 mb-1"
            >
              Confirm password
            </label>
            <input
              id="confirmPassword"
              name="confirmPassword"
              type="password"
              autoComplete="new-password"
              required
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              disabled={loading}
              className="block w-full rounded-md border border-border-default bg-surface-page p-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-border-focus focus:outline-none"
              placeholder="••••••••"
            />
          </div>

          <button
            type="submit"
            className="button button-primary w-full"
            disabled={loading}
          >
            {loading ? 'Creating account…' : 'Create account'}
          </button>
        </form>

        <p className="mt-6 text-center text-sm text-slate-600">
          Already have an account?{' '}
          <a
            href="/login"
            className="text-accent hover:text-accent-hover font-medium"
          >
            Sign in
          </a>
        </p>
      </div>
    </div>
  );
}
