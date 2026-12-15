"use client";

import { NavItem } from "./nav-item";
import Link from "next/link";

const nav = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/org/acme/demo-repo/pr/1", label: "PR Overview" },
  { href: "/triage", label: "Triage" },
  { href: "/review-settings", label: "Review settings" },
  { href: "/cli-ide", label: "CLI / IDE" },
  { href: "/verify", label: "Verify" },
  { href: "/security", label: "Security" },
  { href: "/stacks", label: "Stacks" },
  { href: "/settings", label: "Settings" },
];

export function Sidebar() {
  return (
    <aside className="sidebar h-full flex-shrink-0 border-r border-border bg-bg">
      <div className="flex items-center gap-3 px-5 py-5 border-b border-border bg-bg">
        <div className="w-8 h-8 rounded-sm bg-accent flex items-center justify-center">
          <span className="text-[10px] font-bold text-on-accent">PW</span>
        </div>
        <span className="font-semibold text-lg tracking-tight">PullWise</span>
      </div>
      <nav className="flex-1 px-3 py-4 space-y-1" aria-label="Main navigation">
        {nav.map((item) => (
          <NavItem key={item.href} href={item.href} label={item.label} />
        ))}
      </nav>
      <div className="px-4 py-4 border-t border-border bg-bg">
        <p className="text-xs font-medium text-text">Org: Acme Corp</p>
      </div>
    </aside>
  );
}
