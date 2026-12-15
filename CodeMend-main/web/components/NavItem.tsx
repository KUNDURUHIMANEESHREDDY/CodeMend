'use client';

import * as React from 'react';
import { usePathname } from 'next/navigation';
import Link from 'next/link';

interface NavItemProps {
  icon: React.ReactNode;
  label: string;
  href: string;
}

export function NavItem({ icon, label, href }: NavItemProps) {
  const pathname = usePathname();
  const active = pathname === href;

  return (
    <Link
      href={href}
      className={[
        'flex items-center gap-3 w-full px-4 py-2.5 text-left rounded-lg transition-colors',
        active
          ? 'bg-slate-100 text-slate-900 border-r-2 border-accent border-slate-100'
          : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 border-r-2 border-transparent',
      ].join(' ')}
    >
      <span className="shrink-0 text-sm" aria-hidden="true">{icon}</span>
      <span className="text-sm font-medium">{label}</span>
    </Link>
  );
}
