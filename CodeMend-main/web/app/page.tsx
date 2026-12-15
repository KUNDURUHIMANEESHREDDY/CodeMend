export default function Page() {
  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">CodeMend</h1>
      <p className="text-slate-600">
        White-theme Next.js scaffold replicating the reference design system.
      </p>
      <div className="rounded-lg border border-border-default bg-surface-card p-4">
        <h2 className="text-sm font-medium text-slate-900">Overview</h2>
        <p className="text-sm text-slate-600 mt-1">
          Header, Sidebar, and NavItem shared components are wired into the
          root layout. Tailwind CSS v4 white theme design system is active via
          globals.css.
        </p>
      </div>
    </div>
  )
}
