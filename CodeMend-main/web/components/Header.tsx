'use client';

import * as React from 'react';

interface HeaderProps {
  onMenuToggle?: () => void;
  className?: string;
}

export function Header({ onMenuToggle, className }: HeaderProps) {
  return (
    <header
      className={[
        'fixed top-0 left-0 right-0 z-30 h-[var(--size-header-height)]',
        'border-b border-border-default bg-surface-header',
        'flex items-center justify-between px-6 gap-4',
        className,
      ].join(' ')}
    >
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onMenuToggle}
          aria-label="Toggle sidebar"
          className="md:hidden p-2 text-slate-600 hover:bg-surface-hover rounded-md"
        >
          <span className="sr-only">Open menu</span>
          <svg
            xmlns="http://www.w3.org/2000/svg"
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <line x1="3" y1="12" x2="21" y2="12" />
            <line x1="3" y1="6" x2="21" y2="6" />
            <line x1="3" y1="18" x2="21" y2="18" />
          </svg>
        </button>
        <div className="flex items-center gap-1">
          <div className="w-8 h-8 rounded-lg bg-accent flex items-center justify-center text-white font-bold text-sm">
            CM
          </div>
          <span className="font-semibold text-slate-900 text-sm tracking-tight">
            CodeMend
          </span>
        </div>
      </div>

      <div className="flex items-center gap-4 ml-auto">
        <button
          type="button"
          className="hidden md:flex items-center gap-2 px-3 py-1.5 rounded-lg text-slate-600 hover:bg-surface-hover hover:text-slate-900 transition-colors"
          aria-label="User profile"
        >
          <span className="text-xs font-medium text-slate-700">Account</span>
          <svg
            xmlns="http://www.w3.org/2000/svg"
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <circle cx="12" cy="8" r="7" />
            <path d="M5 21c1.9 5.6 7.3 11 13 11s11-5.4 13-11" />
          </svg>
        </button>
      </div>
    </header>
  );
}
