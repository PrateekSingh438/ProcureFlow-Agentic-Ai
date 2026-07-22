"use client";

import { FileClock, Search, ShieldCheck } from "lucide-react";
import { useMemo, useState } from "react";

import { EmptyState } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { type AuditEvent, formatDate } from "@/lib/procurement";

export function AuditLog({ events }: { events: AuditEvent[] }) {
  const [query, setQuery] = useState("");
  const filtered = useMemo(
    () => events.filter((event) => `${event.actor} ${event.action} ${event.object} ${event.detail}`.toLowerCase().includes(query.toLowerCase())),
    [events, query],
  );

  return (
    <div>
      <header>
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.17em] text-evergreen/60"><FileClock size={14} /> Traceable by design</div>
        <h1 className="mt-2 font-display text-3xl font-semibold tracking-tight">Audit log</h1>
        <p className="mt-2 text-sm text-ink/55">A chronological record of human and automated actions.</p>
      </header>
      <Card className="mt-7 overflow-hidden rounded-2xl shadow-sm">
        <div className="border-b border-ink/[0.07] p-4">
          <div className="relative"><Search className="absolute left-3 top-1/2 -translate-y-1/2 text-ink/35" size={15} /><input aria-label="Search audit events" className="h-10 w-full rounded-xl border border-ink/10 bg-white pl-9 pr-3 text-xs outline-none focus:border-evergreen focus:ring-4 focus:ring-mint/20" onChange={(event) => setQuery(event.target.value)} placeholder="Search actor, action, or object…" value={query} /></div>
        </div>
        {filtered.length === 0 ? (
          <div className="p-5"><EmptyState copy="Try a different actor, action, or object." title="No matching audit events" /></div>
        ) : (
          <ol className="divide-y divide-ink/[0.06]">{filtered.map((event) => <li className="grid gap-3 p-4 sm:grid-cols-[auto_1fr_auto] sm:items-start sm:p-5" key={event.id}><span className={`grid h-9 w-9 place-items-center rounded-xl ${event.tone === "success" ? "bg-emerald-50 text-emerald-700" : event.tone === "warning" ? "bg-amber-50 text-amber-700" : "bg-ink/[0.05] text-ink/50"}`}><ShieldCheck size={16} /></span><div><div className="flex flex-wrap items-center gap-2"><p className="text-sm font-semibold">{event.action}</p><Badge tone={event.tone}>{event.actor}</Badge></div><p className="mt-1 text-xs font-medium text-evergreen">{event.object}</p><p className="mt-2 text-xs leading-5 text-ink/50">{event.detail}</p></div><time className="text-[10px] text-ink/35 sm:text-right" dateTime={event.timestamp}>{formatDate(event.timestamp, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</time></li>)}</ol>
        )}
        <div className="border-t border-ink/[0.07] bg-ink/[0.02] px-5 py-3 text-[10px] text-ink/40">Showing {filtered.length} of {events.length} events · Times shown in your local timezone</div>
      </Card>
    </div>
  );
}
