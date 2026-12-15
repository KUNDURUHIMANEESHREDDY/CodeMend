import type { Metadata } from 'next'
import { Plus_Jakarta_Sans, Geist_Mono } from 'next/font/google'
import './globals.css'
import { Header } from '@/components/Header'
import { Sidebar } from '@/components/Sidebar'

const sans = Plus_Jakarta_Sans({ subsets: ['latin'], variable: '--font-sans' })
const mono = Geist_Mono({ subsets: ['latin'], variable: '--font-mono' })

export const metadata: Metadata = {
  title: 'CodeMend',
  description: 'CodeMend white-theme pages',
}

const navItems = [
  { href: '/', label: 'Overview', icon: <span className="text-xs">🏠</span> },
  { href: '/findings', label: 'Findings', icon: <span className="text-xs">🔎</span> },
  { href: '/repairs', label: 'Repairs', icon: <span className="text-xs">🔧</span> },
  { href: '/audit', label: 'Audit', icon: <span className="text-xs">📋</span> },
]

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="en">
      <body className={`${sans.variable} ${mono.variable} font-sans antialiased`}>
        <Header />
        <Sidebar items={navItems} />
        <main className="pt-[var(--size-header-height)] pl-[var(--size-sidebar-width)] min-h-screen p-6">
          {children}
        </main>
      </body>
    </html>
  )
}
