"use client";

import { AlertTriangle, Award, Check, ChevronRight, ExternalLink, FileText, ShieldCheck, X } from "lucide-react";
import { useState } from "react";

import { EmptyState } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { QUOTE_STATUS_LABELS, type Quote, formatMoney } from "@/lib/procurement";
import { cn } from "@/lib/utils";

export function VendorComparison({ quotes, budget, currency }: { quotes: Quote[]; budget: number; currency: string }) {
  const [selectedId, setSelectedId] = useState(quotes[0]?.id);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const selected = quotes.find((quote) => quote.id === selectedId) ?? quotes[0];

  if (!selected) return null;

  const recommended = quotes.find((quote) => quote.isRecommended);
  const evidenceCount = quotes.reduce((total, quote) => total + quote.evidence.length, 0);

  return (
    <section aria-labelledby="comparison-heading">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="font-display text-xl font-semibold" id="comparison-heading">Vendor comparison</h2>
            <Badge tone={evidenceCount ? "success" : "neutral"}><ShieldCheck className="mr-1" size={11} /> {evidenceCount ? `${evidenceCount} evidence links` : "No evidence linked"}</Badge>
          </div>
          <p className="mt-1 max-w-3xl text-xs leading-5 text-ink/45">
            The workflow evaluates technical, commercial, delivery, risk, and compliance inputs. Request-specific weights may override the backend defaults.
          </p>
        </div>
        <Button disabled={!evidenceCount} onClick={() => setEvidenceOpen(true)}><FileText size={15} /> {evidenceCount ? "Open evidence viewer" : "No evidence available"}</Button>
      </div>

      <div className="mt-4 grid gap-3 lg:grid-cols-3">
        {quotes.map((quote) => (
          <button
            aria-pressed={selected.id === quote.id}
            className={cn("relative rounded-2xl border bg-white p-4 text-left transition hover:-translate-y-0.5 hover:shadow-md", selected.id === quote.id ? "border-evergreen ring-2 ring-mint/30" : "border-ink/10")}
            key={quote.id}
            onClick={() => setSelectedId(quote.id)}
            type="button"
          >
            {quote.id === recommended?.id ? <span className="absolute -top-2.5 left-4 inline-flex items-center gap-1 rounded-full bg-evergreen px-2.5 py-1 text-[10px] font-bold text-white"><Award size={11} /> Recommended</span> : null}
            <div className="mt-1 flex items-start justify-between"><div><p className="text-sm font-semibold">{quote.vendor}</p><p className="mt-1 text-xs text-ink/40">{quote.deliveryDays} day delivery</p></div><div className="text-right"><span className={cn("font-display text-2xl font-semibold", quote.score >= 90 ? "text-evergreen" : "text-ink")}>{quote.score}</span><p className="text-[9px] uppercase tracking-wider text-ink/35">score</p></div></div>
            <p className="mt-5 font-display text-xl font-semibold">{formatMoney(quote.total, currency)}</p>
            <p className={`mt-1 text-[10px] font-medium ${quote.total <= budget ? "text-emerald-700" : "text-red-700"}`}>{formatMoney(Math.abs(budget - quote.total), currency)} {quote.total <= budget ? "under" : "over"} budget</p>
            <div className="mt-4 flex items-center justify-between border-t border-ink/[0.06] pt-3"><Badge tone={quote.status === "verified" ? "success" : quote.status === "failed" ? "danger" : "warning"}>{QUOTE_STATUS_LABELS[quote.status]}</Badge><ChevronRight className="text-ink/30" size={16} /></div>
          </button>
        ))}
      </div>

      <Card className="mt-4 grid overflow-hidden rounded-2xl shadow-sm lg:grid-cols-[0.7fr_1.3fr]">
        <div className="border-b border-ink/[0.07] bg-evergreen/[0.035] p-5 lg:border-b-0 lg:border-r">
          <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-evergreen/60">Selected offer</p>
          <h3 className="mt-2 font-display text-xl font-semibold">{selected.vendor}</h3>
          <dl className="mt-5 grid grid-cols-2 gap-4 text-xs"><div><dt className="text-ink/40">Payment</dt><dd className="mt-1 font-semibold">{selected.paymentTerms}</dd></div><div><dt className="text-ink/40">Warranty</dt><dd className="mt-1 font-semibold">{selected.warranty}</dd></div></dl>
          <Button className="mt-6 w-full" disabled={!selected.evidence.length} onClick={() => setEvidenceOpen(true)}>Inspect {selected.evidence.length} {selected.evidence.length === 1 ? "source" : "sources"} <ExternalLink size={14} /></Button>
        </div>
        <div className="grid gap-5 p-5 sm:grid-cols-2">
          <div>
            <p className="flex items-center gap-2 text-xs font-semibold text-emerald-800"><Check className="rounded-full bg-emerald-100 p-0.5" size={16} /> Recorded strengths</p>
            {selected.strengths.length ? <ul className="mt-3 space-y-2">{selected.strengths.map((item) => <li className="flex gap-2 text-xs leading-5 text-ink/60" key={item}><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-emerald-600" />{item}</li>)}</ul> : <p className="mt-3 text-xs text-ink/45">No strengths are recorded.</p>}
          </div>
          <div>
            <p className="flex items-center gap-2 text-xs font-semibold text-amber-800"><AlertTriangle className="rounded-full bg-amber-100 p-0.5" size={16} /> Recorded risks</p>
            {selected.risks.length ? <ul className="mt-3 space-y-2">{selected.risks.map((item) => <li className="flex gap-2 text-xs leading-5 text-ink/60" key={item}><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-amber-600" />{item}</li>)}</ul> : <p className="mt-3 text-xs text-ink/45">No risks are recorded.</p>}
          </div>
        </div>
      </Card>

      {evidenceOpen ? (
        <div aria-labelledby="evidence-title" aria-modal="true" className="fixed inset-0 z-[60] flex justify-end bg-ink/35 backdrop-blur-sm" role="dialog">
          <button aria-label="Close evidence viewer" className="absolute inset-0 cursor-default" onClick={() => setEvidenceOpen(false)} type="button" />
          <aside className="relative h-full w-full max-w-xl overflow-y-auto bg-canvas shadow-2xl">
            <header className="sticky top-0 z-10 flex items-center justify-between border-b border-ink/10 bg-canvas/95 px-5 py-4 backdrop-blur"><div><p className="text-[10px] font-bold uppercase tracking-wider text-evergreen/60">Source evidence</p><h2 className="mt-1 font-display text-lg font-semibold" id="evidence-title">{selected.vendor}</h2></div><button aria-label="Close evidence viewer" className="rounded-xl p-2 hover:bg-ink/[0.05]" onClick={() => setEvidenceOpen(false)} type="button"><X size={19} /></button></header>
            <div className="p-5">
              {selected.evidence.length ? (
                <div className="space-y-3">{selected.evidence.map((evidence) => <article className="rounded-2xl border border-ink/10 bg-white p-4" key={`${evidence.field}-${evidence.page}`}><div className="flex items-start justify-between gap-3"><div><p className="text-[10px] font-bold uppercase tracking-wider text-ink/35">{evidence.field}</p><p className="mt-1 font-display text-lg font-semibold">{evidence.value}</p></div><Badge tone={evidence.confidence >= 0.95 ? "success" : "warning"}>{Math.round(evidence.confidence * 100)}% confidence</Badge></div><blockquote className="mt-3 border-l-2 border-mint pl-3 text-xs italic leading-5 text-ink/55">“{evidence.excerpt}”</blockquote><p className="mt-3 text-[10px] font-semibold text-evergreen">Source page {evidence.page}</p></article>)}</div>
              ) : (
                <EmptyState copy="This offer has no source excerpts in the current workspace response." title="No evidence links available" />
              )}
              <p className="mt-5 rounded-xl bg-evergreen/[0.05] p-3 text-[10px] leading-5 text-ink/55"><strong>Evidence policy:</strong> Extracted facts retain source page, excerpt, and confidence. Values below 90% require human verification.</p>
            </div>
          </aside>
        </div>
      ) : null}
    </section>
  );
}
