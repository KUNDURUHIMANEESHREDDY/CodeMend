'use client';

import * as React from 'react';
import { NavItem } from './NavItem';

export interface SidebarItem {
  href: string;
  label: string;
  icon: React.ReactNode;
}

interface SidebarProps {
  items: SidebarItem[];
}

export function Sidebar({ items }: SidebarProps) {
  return (
    <aside
      className="fixed left-0 top-[var(--size-header-height)] bottom-0 z-20 border-r border-border-default bg-surface-sidebar transition-all duration-300 ease-in-out w-[var(--size-sidebar-width)]"
      aria-label="Main navigation"
    >
      <nav className="h-full overflow-y-auto py-4 px-2 space-y-1">
        {items.map((item) => (
          <NavItem
            key={item.href}
            icon={item.icon}
            label={item.label}
            href={item.href}
          />
        ))}
      </nav>
    </aside>
  );
}
