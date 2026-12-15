import Link from "next/link";

const features = [
  {
    number: "01",
    title: "Review",
    desc: "Validate your code with best-in-class reviews",
  },
  {
    number: "02",
    title: "Prioritize",
    desc: "Score, rank, and route PRs to ship value faster",
  },
  {
    number: "03",
    title: "Understand",
    desc: "Understand every change, however big or complex",
  },
  {
    number: "04",
    title: "Secure",
    desc: "Continuously find and fix threats in your codebase",
  },
  {
    number: "05",
    title: "Verify",
    desc: "Generate tests from PR diffs and run them",
  },
];

const trustLogos = [
  "NVIDIA",
  "Indeed",
  "Adyen",
  "JFrog",
  "BMW",
  "Swiggy",
  "Visma",
  "Trivago",
  "Campfire",
  "Life360",
  "Groupon",
  "Bun",
  "Clerk",
  "Dialpad",
  "TaskRabbit",
];

export default function Home() {
  return (
    <div className="min-h-screen bg-bg text-text">
      {/* Top navigation */}
      <header className="sticky top-0 z-50 border-b border-border bg-bg/80 backdrop-blur">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-sm bg-accent flex items-center justify-center">
              <span className="text-[10px] font-bold text-on-accent">PW</span>
            </div>
            <span className="font-semibold text-lg tracking-tight">PullWise</span>
          </div>
          <nav className="hidden md:flex items-center gap-8 text-sm font-medium">
            <Link href="/dashboard" className="text-text hover:text-accent transition-colors">
              Product
            </Link>
            <Link href="/dashboard" className="text-text-muted hover:text-text transition-colors">
              Customers
            </Link>
            <Link href="/dashboard" className="text-text-muted hover:text-text transition-colors">
              Pricing
            </Link>
            <Link href="/dashboard" className="text-text-muted hover:text-text transition-colors">
              Resources
            </Link>
            <a href="/contact-us" className="text-text-muted hover:text-text transition-colors">
              Contact Us
            </a>
          </nav>
          <div className="flex items-center gap-4">
            <a href="/login" className="text-sm font-medium text-text hover:text-accent transition-colors">
              Log In
            </a>
            <a href="/login?free-trial=" className="btn-primary btn-lg">
              Get a free trial
            </a>
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="pt-[146px] pb-[146px] px-6">
        <div className="max-w-4xl mx-auto text-center">
          <h1 className="text-3xl font-medium tracking-tight mb-6 text-balance leading-[1.2]">
            The fastest path from idea to done, without sacrificing quality, security, or control
          </h1>
          <p className="text-base font-normal text-text-muted max-w-2xl mx-auto mb-10 leading-relaxed">
            Trust everything you ship with CodeRabbit
          </p>
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            <a href="/dashboard" className="btn-primary btn-lg">
              Try it for free
            </a>
            <a href="/dashboard" className="btn-secondary btn-lg">
              See the dashboard
            </a>
          </div>
        </div>
      </section>

      {/* Product workflow steps */}
      <section className="px-6 pb-[146px]">
        <div className="max-w-7xl mx-auto">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-[48px]">
            {features.map((f) => (
              <div key={f.number} className="card">
                <div className="flex items-start gap-3 mb-4">
                  <span className="text-xs font-medium text-text-muted uppercase tracking-tighter">
                    {f.number}
                  </span>
                </div>
                <h3 className="text-xl font-medium mb-3 leading-[1.17]">{f.title}</h3>
                <p className="text-base font-normal text-text-muted leading-relaxed">{f.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Stats band */}
      <section className="border-y border-border bg-surface px-6 py-[48px]">
        <div className="max-w-7xl mx-auto">
          <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-6">
            <div className="flex flex-col gap-2">
              <span className="text-2xl font-medium">Trusted by</span>
              <span className="text-base font-normal text-text-muted">20K customers</span>
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-2xl font-medium">8.5M</span>
              <span className="text-base font-normal text-text-muted">Repositories</span>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-xs font-medium text-text-muted uppercase tracking-tighter">
                Most installed AI App on
              </span>
              <div className="flex items-center gap-2">
                <div className="w-5 h-5 rounded border border-border flex items-center justify-center text-[10px]">
                  GH
                </div>
                <span className="text-sm font-medium text-text">GitHub</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Trust logos */}
      <section className="px-6 pb-[146px]">
        <div className="max-w-7xl mx-auto">
          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-8 gap-[48px] items-center">
            {trustLogos.map((logo) => (
              <div key={logo} className="flex items-center justify-center opacity-60 hover:opacity-100 transition-opacity">
                <span className="text-[11px] font-medium text-text tracking-tighter">{logo}</span>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
