"use client";

import {
  CheckSquare2,
  ChevronDown,
  ClipboardList,
  FileClock,
  HelpCircle,
  LayoutDashboard,
  Menu,
  Plus,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { useState, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { Workspace } from "@/lib/procurement";
import { cn } from "@/lib/utils";

export type AppView = "dashboard" | "request" | "clarifications" | "approvals" | "audit";

const navigation = [
  { id: "dashboard" as const, label: "Overview", icon: LayoutDashboard },
  { id: "request" as const, label: "Requests", icon: ClipboardList },
  { id: "clarifications" as const, label: "Clarifications", icon: HelpCircle },
  { id: "approvals" as const, label: "Approvals", icon: CheckSquare2 },
  { id: "audit" as const, label: "Audit log", icon: FileClock },
];

export function AppShell({
  children,
  user,
  view,
  onNavigate,
  onCreate,
  onSignOut,
  demoMode,
  clarificationCount,
  approvalCount,
}: {
  children: ReactNode;
  user: Workspace["user"];
  view: AppView;
  onNavigate: (view: AppView) => void;
  onCreate: () => void;
  onSignOut: () => void;
  demoMode: boolean;
  clarificationCount: number;
  approvalCount: number;
}) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);

  const navigate = (destination: AppView) => {
    onNavigate(destination);
    setMobileOpen(false);
  };
  const badges: Partial<Record<AppView, number>> = {
    clarifications: clarificationCount,
    approvals: approvalCount,
  };

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <a className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:rounded-lg focus:bg-evergreen focus:px-4 focus:py-2 focus:text-white" href="#workspace-content">Skip to content</a>
      {mobileOpen ? <button aria-label="Close navigation" className="fixed inset-0 z-30 bg-ink/30 backdrop-blur-sm lg:hidden" onClick={() => setMobileOpen(false)} /> : null}

      <aside className={cn("fixed inset-y-0 left-0 z-40 flex w-[17rem] flex-col border-r border-white/10 bg-ink px-4 py-5 text-white transition-transform lg:translate-x-0", mobileOpen ? "translate-x-0" : "-translate-x-full")}>
        <div className="flex items-center justify-between px-2">
          <button className="flex items-center gap-3 text-left" onClick={() => navigate("dashboard")} type="button">
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-mint text-ink"><Sparkles size={17} /></span>
            <span><span className="block font-display text-lg font-bold tracking-tight">ProcureFlow</span><span className="block text-[10px] font-semibold uppercase tracking-[0.16em] text-white/35">Decision workspace</span></span>
          </button>
          <button aria-label="Close navigation" className="rounded-lg p-2 text-white/60 hover:bg-white/10 lg:hidden" onClick={() => setMobileOpen(false)} type="button"><X size={19} /></button>
        </div>

        <Button className="mt-7 w-full border-mint bg-mint text-ink hover:bg-[#9ae4c5]" onClick={onCreate}><Plus size={16} /> New request</Button>

        <nav aria-label="Primary" className="mt-8 space-y-1">
          <p className="mb-2 px-3 text-[10px] font-bold uppercase tracking-[0.18em] text-white/30">Workspace</p>
          {navigation.map(({ id, label, icon: Icon }) => (
            <button
              aria-current={view === id ? "page" : undefined}
              className={cn("flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm font-medium text-white/55 transition hover:bg-white/[0.07] hover:text-white", view === id && "bg-white/10 text-white shadow-sm")}
              key={id}
              onClick={() => navigate(id)}
              type="button"
            >
              <Icon size={18} /> <span className="flex-1">{label}</span>{badges[id] ? <span className="grid h-5 min-w-5 place-items-center rounded-full bg-mint px-1 text-[10px] font-bold text-ink">{badges[id]}</span> : null}
            </button>
          ))}
        </nav>

        <div className="mt-auto rounded-2xl border border-white/10 bg-white/[0.05] p-3.5">
          <div className="flex items-center gap-2 text-xs font-semibold text-mint"><ShieldCheck size={15} /> Human control active</div>
          <p className="mt-2 text-[11px] leading-5 text-white/40">Messages, awards, and purchase orders require explicit approval.</p>
        </div>
        <div className="mt-3 flex items-center gap-3 px-2 py-2">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-white/10 text-xs font-bold">MC</span>
          <div className="min-w-0 flex-1"><p className="truncate text-xs font-semibold">{user.name}</p><p className="truncate text-[10px] text-white/35">{user.role}</p></div>
        </div>
      </aside>

      <div className="lg:pl-[17rem]">
        <header className="sticky top-0 z-20 flex h-[4.6rem] items-center gap-3 border-b border-ink/[0.07] bg-canvas/90 px-4 backdrop-blur-xl sm:px-6 lg:px-8">
          <button aria-label="Open navigation" className="rounded-xl border border-ink/10 bg-white p-2.5 lg:hidden" onClick={() => setMobileOpen(true)} type="button"><Menu size={18} /></button>
          <div className="ml-auto flex items-center gap-2">
            <Badge className="hidden border-evergreen/10 bg-evergreen/[0.06] text-evergreen sm:inline-flex" tone="neutral"><span className="mr-1.5 h-1.5 w-1.5 rounded-full bg-mint ring-2 ring-mint/30" /> {demoMode ? "Seeded demo" : "Live workspace"}</Badge>
            <div className="relative">
              <button aria-expanded={profileOpen} aria-label="Open user menu" className="flex items-center gap-2 rounded-xl border border-ink/10 bg-white p-1.5 pr-2 text-left" onClick={() => setProfileOpen((open) => !open)} type="button"><span className="grid h-8 w-8 place-items-center rounded-lg bg-evergreen text-[11px] font-bold text-white">MC</span><ChevronDown className="text-ink/40" size={14} /></button>
              {profileOpen ? (
                <div className="absolute right-0 top-12 w-56 rounded-2xl border border-ink/10 bg-white p-2 shadow-panel">
                  <div className="border-b border-ink/[0.07] px-3 py-2"><p className="text-xs font-semibold">{user.name}</p><p className="mt-0.5 truncate text-[11px] text-ink/45">{user.email}</p></div>
                  <button className="mt-1 w-full rounded-lg px-3 py-2 text-left text-xs font-medium hover:bg-ink/[0.05]" onClick={onSignOut} type="button">Sign out</button>
                </div>
              ) : null}
            </div>
          </div>
        </header>

        <main className="mx-auto max-w-[1500px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8" id="workspace-content">{children}</main>
      </div>
    </div>
  );
}
