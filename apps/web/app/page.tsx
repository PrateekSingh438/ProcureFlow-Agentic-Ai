import { ArrowRight, CheckCircle2, FileSearch, Fingerprint, GitBranch, Sparkles } from "lucide-react";

import { ServiceReadiness } from "@/components/service-readiness";
import { Badge } from "@/components/ui/badge";

const principles = [
  {
    icon: FileSearch,
    title: "Evidence, attached",
    copy: "Every future claim is designed to carry its source, confidence, and verification state.",
  },
  {
    icon: GitBranch,
    title: "Deterministic decisions",
    copy: "Arithmetic and policy checks stay in typed code, with AI focused on interpretation.",
  },
  {
    icon: Fingerprint,
    title: "Humans stay in control",
    copy: "External messages and financial actions require explicit, auditable approval.",
  },
] as const;

export default function Home() {
  return (
    <main className="relative min-h-screen overflow-hidden">
      <div className="grid-pattern pointer-events-none absolute inset-x-0 top-0 h-[48rem]" />

      <nav className="relative z-10 mx-auto flex max-w-7xl items-center justify-between px-5 py-6 sm:px-8 lg:px-10">
        <a className="flex items-center gap-3" href="#top" aria-label="ProcureFlow home">
          <span className="grid h-10 w-10 place-items-center rounded-2xl bg-evergreen text-paper shadow-lg shadow-evergreen/20">
            <Sparkles aria-hidden="true" size={19} />
          </span>
          <span className="font-display text-lg font-bold tracking-[-0.03em]">ProcureFlow</span>
        </a>
        <Badge className="hidden sm:inline-flex" tone="neutral">Phase 0 · Foundation</Badge>
      </nav>

      <section className="relative z-10 mx-auto max-w-7xl px-5 pb-16 pt-14 sm:px-8 sm:pt-20 lg:px-10 lg:pb-24">
        <div className="grid items-center gap-14 lg:grid-cols-[1.12fr_0.88fr] lg:gap-20">
          <div id="top">
            <div className="mb-7 inline-flex items-center gap-2 rounded-full border border-evergreen/15 bg-paper/70 px-3 py-1.5 text-xs font-semibold text-evergreen shadow-sm backdrop-blur">
              <CheckCircle2 aria-hidden="true" size={14} />
              Human-governed procurement intelligence
            </div>
            <h1 className="max-w-4xl font-display text-[clamp(3.25rem,7vw,6.6rem)] font-semibold leading-[0.93] tracking-[-0.065em] text-ink">
              Make every vendor decision
              <span className="text-evergreen"> defensible.</span>
            </h1>
            <p className="mt-8 max-w-2xl text-lg leading-8 text-ink/70 sm:text-xl">
              ProcureFlow is the foundation for evidence-backed quotation analysis, transparent ranking, and approval-gated action—built for teams who need speed without losing accountability.
            </p>
            <div className="mt-9 flex flex-wrap items-center gap-4">
              <a
                className="inline-flex min-h-12 items-center gap-2 rounded-full bg-evergreen px-6 text-sm font-bold text-paper shadow-lg shadow-evergreen/20 transition hover:-translate-y-0.5 hover:bg-[#103f35] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-evergreen focus-visible:ring-offset-2"
                href="#foundation"
              >
                Explore the foundation
                <ArrowRight aria-hidden="true" size={16} />
              </a>
              <span className="text-sm font-medium text-ink/70">Next.js · FastAPI · PostgreSQL · Redis</span>
            </div>
          </div>

          <ServiceReadiness />
        </div>
      </section>

      <section className="relative z-10 border-t border-ink/[0.08] bg-paper/55 backdrop-blur-sm" id="foundation">
        <div className="mx-auto max-w-7xl px-5 py-16 sm:px-8 lg:px-10 lg:py-20">
          <div className="mb-10 grid gap-5 md:grid-cols-2 md:items-end">
            <div>
              <p className="mb-3 text-xs font-bold uppercase tracking-[0.2em] text-evergreen/80">Built into the architecture</p>
              <h2 className="max-w-xl font-display text-3xl font-semibold tracking-[-0.045em] sm:text-4xl">Trust is a system property.</h2>
            </div>
            <p className="max-w-xl text-sm leading-7 text-ink/70 md:justify-self-end">
              Phase 0 establishes typed boundaries, observable dependencies, and repeatable delivery before domain automation is introduced.
            </p>
          </div>

          <div className="grid gap-4 md:grid-cols-3">
            {principles.map(({ icon: Icon, title, copy }, index) => (
              <article className="group rounded-[1.5rem] border border-ink/[0.08] bg-paper p-6 transition hover:-translate-y-1 hover:border-evergreen/20 hover:shadow-panel" key={title}>
                <div className="mb-10 flex items-start justify-between">
                  <span className="grid h-11 w-11 place-items-center rounded-2xl bg-evergreen/[0.08] text-evergreen transition group-hover:bg-evergreen group-hover:text-paper">
                    <Icon aria-hidden="true" size={19} />
                  </span>
                  <span className="font-display text-sm font-bold text-ink/20">0{index + 1}</span>
                </div>
                <h3 className="font-display text-xl font-semibold tracking-[-0.025em]">{title}</h3>
                <p className="mt-3 text-sm leading-6 text-ink/70">{copy}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <footer className="relative z-10 mx-auto flex max-w-7xl flex-col gap-3 px-5 py-8 text-xs text-ink/70 sm:flex-row sm:items-center sm:justify-between sm:px-8 lg:px-10">
        <p>ProcureFlow · Agentic vendor evaluation</p>
        <p>Phase 0 keeps all high-impact actions out of scope.</p>
      </footer>
    </main>
  );
}
