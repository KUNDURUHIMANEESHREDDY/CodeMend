"use client";

import Link from "next/link";
import { useState } from "react";

export default function SignupPage() {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
  };

  return (
    <div className="min-h-screen bg-bg text-text flex items-center justify-center p-6">
      <div className="card w-full max-w-md p-8">
        <div className="text-center mb-8">
          <h1 className="text-4xl font-bold text-text mb-2">Create account</h1>
          <p className="text-text-muted">Join PullWise today</p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-5">
          <div>
            <label className="block text-xs text-text-muted mb-1">Full name</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              className="input w-full"
            />
          </div>
          <div>
            <label className="block text-xs text-text-muted mb-1">Email address</label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              className="input w-full"
            />
          </div>
          <div>
            <label className="block text-xs text-text-muted mb-1">Password</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              className="input w-full"
            />
          </div>
          <button type="submit" className="btn-primary w-full">
            Create account
          </button>
        </form>

        <div className="mt-6 border-t border-border pt-6">
          <p className="text-sm text-text-muted text-center mb-4">Already have an account?</p>
          <Link href="/login" className="block text-center text-sm font-bold text-[#25E2A8] hover:text-[#25E2A8] underline decoration-1">
            Sign in
          </Link>
        </div>
      </div>
    </div>
  );
}
