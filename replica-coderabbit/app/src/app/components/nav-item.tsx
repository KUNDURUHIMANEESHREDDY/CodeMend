"use client";

import Link from "next/link";

type NavItemProps = {
  href: string;
  label: string;
};

export function NavItem({ href, label }: NavItemProps) {
  return (
    <Link
      href={href}
      className={`
        flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-sm transition-colors
        text-text-muted hover:bg-surface-elevated hover:text-text
      `}
    >
      <span className="flex-shrink-0">{label}</span>
    </Link>
  );
}
