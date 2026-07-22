"use client";

import { ArrowLeft, CalendarDays, Check, ChevronDown, CircleDollarSign, Copy, Paperclip, Play, ShieldCheck, UserRound } from "lucide-react";
import { useState } from "react";

import { QuotationUpload } from "@/components/quotation-upload";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { VendorComparison } from "@/components/vendor-comparison";
import { WorkflowTimeline } from "@/components/workflow-timeline";
import { QUOTE_EXTRACTION_LABELS, QUOTE_STATUS_LABELS, type ProcurementRequest, STATUS_LABELS, formatDate, formatMoney } from "@/lib/procurement";

type DetailTab = "overview" | "quotations" | "comparison" | "activity";

export function RequestDetail({ request, onBack, onApproval, onQuotationUpload, onStartEvaluation, demoMode = true }: { request: ProcurementRequest; onBack: () => void; onApproval: () => void; onQuotationUpload?: (file: File) => Promise<void>; onStartEvaluation?: () => Promise<void>; demoMode?: boolean }) {
  const [tab, setTab] = useState<DetailTab>("overview");
  const [copied, setCopied] = useState(false);
  const [evaluationBusy, setEvaluationBusy] = useState(false);
  const [evaluationError, setEvaluationError] = useState<string>();
  const hasEligibleQuotes = request.quotes.some(
    (quote) => quote.status !== "processing" && quote.status !== "failed",
  );

  const copyReference = async () => {
    await navigator.clipboard?.writeText(request.reference);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1000);
  };

  const startEvaluation = async () => {
    if (!onStartEvaluation) return;
    setEvaluationError(undefined);
    setEvaluationBusy(true);
    try {
      await onStartEvaluation();
    } catch (caught) {
      setEvaluationError(caught instanceof Error ? caught.message : "Evaluation could not be started.");
    } finally {
      setEvaluationBusy(false);
    }
  };

  return (
    <div>
      <button className="mb-5 inline-flex items-center gap-2 text-xs font-semibold text-ink/45 hover:text-evergreen" onClick={onBack} type="button"><ArrowLeft size={15} /> Back to overview</button>
      <header className="flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2"><Badge tone={request.status === "approved" ? "success" : request.status === "rejected" || request.status === "failed" ? "danger" : request.status === "draft" ? "neutral" : "warning"}>{STATUS_LABELS[request.status]}</Badge><button className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-[0.14em] text-ink/35 hover:text-evergreen" onClick={copyReference} type="button">{request.reference}{copied ? <Check size={11} /> : <Copy size={11} />}</button></div>
          <h1 className="mt-3 font-display text-3xl font-semibold tracking-[-0.045em] sm:text-4xl">{request.title}</h1>
          <p className="mt-3 max-w-3xl text-sm leading-6 text-ink/55">{request.description}</p>
        </div>
        <div className="flex flex-wrap gap-2">{hasEligibleQuotes && !["evaluating", "needs_clarification", "awaiting_approval", "approved", "rejected"].includes(request.status) ? <Button loading={evaluationBusy} onClick={() => void startEvaluation()} variant="primary"><Play size={15} /> Start evaluation</Button> : null}{request.status === "awaiting_approval" && request.recommendation?.outcome === "recommend_vendor" ? <Button onClick={onApproval} variant="primary">Review approval <ChevronDown size={15} /></Button> : null}</div>
      </header>
      {evaluationError ? <div className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800" role="alert">{evaluationError}</div> : null}

      <dl className="mt-6 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {[
          [CircleDollarSign, "Budget", formatMoney(request.budget, request.currency)],
          [CalendarDays, "Required by", formatDate(request.dueDate)],
          [UserRound, "Owner", request.owner],
          [ShieldCheck, "Governance", "Approval gated"],
        ].map(([Icon, label, value]) => { const DetailIcon = Icon as typeof CircleDollarSign; return <div className="flex items-center gap-3 rounded-2xl border border-ink/[0.07] bg-white/55 px-4 py-3" key={String(label)}><span className="grid h-8 w-8 place-items-center rounded-xl bg-evergreen/[0.06] text-evergreen"><DetailIcon size={15} /></span><div><dt className="text-[9px] font-bold uppercase tracking-wider text-ink/30">{String(label)}</dt><dd className="mt-0.5 text-xs font-semibold">{String(value)}</dd></div></div>; })}
      </dl>

      <nav aria-label="Request sections" className="mt-7 flex gap-1 overflow-x-auto border-b border-ink/10">
        {(["overview", "quotations", "comparison", "activity"] as DetailTab[]).map((item) => <button aria-current={tab === item ? "page" : undefined} className={`whitespace-nowrap border-b-2 px-4 py-3 text-xs font-semibold capitalize ${tab === item ? "border-evergreen text-evergreen" : "border-transparent text-ink/40 hover:text-ink"}`} key={item} onClick={() => setTab(item)} type="button">{item}{item === "quotations" ? ` (${request.quotes.length})` : ""}</button>)}
      </nav>

      {tab === "overview" ? (
        <div className="mt-6 grid gap-6 xl:grid-cols-[1.25fr_0.75fr]">
          <div className="space-y-6">
            <Card className="rounded-2xl p-5 shadow-sm sm:p-6"><div className="flex items-start justify-between"><div><h2 className="font-display text-xl font-semibold">Confirmed requirements</h2><p className="mt-1 text-xs text-ink/45">Human-reviewed and locked for evaluation.</p></div><Badge tone="success"><Check className="mr-1" size={11} /> {request.requirements.length} confirmed</Badge></div><div className="mt-5 divide-y divide-ink/[0.06]">{request.requirements.map((requirement) => <div className="grid gap-2 py-3 sm:grid-cols-[0.6fr_1.4fr_auto] sm:items-center" key={requirement.id}><p className="text-xs font-semibold text-ink/50">{requirement.label}</p><p className="text-sm font-medium">{requirement.value}</p><Badge tone={requirement.importance === "required" ? "info" : "neutral"}>{requirement.importance}</Badge></div>)}</div></Card>
            {request.quotes.length ? <VendorComparison budget={request.budget} currency={request.currency} quotes={request.quotes} /> : null}
          </div>
          <div className="space-y-6"><Card className="rounded-2xl p-5 shadow-sm"><WorkflowTimeline demo={demoMode} events={request.timeline} /></Card><Card className="rounded-2xl p-5 shadow-sm"><div className="flex items-center gap-2"><Paperclip className="text-evergreen" size={16} /><h2 className="font-display text-base font-semibold">Quotation evidence</h2></div><p className="mt-4 text-xs leading-5 text-ink/45">{request.quotes.length ? `${request.quotes.length} secured ${request.quotes.length === 1 ? "quotation is" : "quotations are"} available in the quotation and comparison tabs.` : "No quotation document has been uploaded for this request."}</p></Card></div>
        </div>
      ) : null}

      {tab === "quotations" ? <div className="mt-6 grid gap-6 xl:grid-cols-[0.8fr_1.2fr]"><Card className="rounded-2xl p-5 shadow-sm"><QuotationUpload demoMode={demoMode} onUpload={onQuotationUpload} verifiedCount={request.quotes.filter((quote) => quote.status === "verified").length} /></Card><Card className="overflow-hidden rounded-2xl shadow-sm"><div className="border-b border-ink/[0.07] p-5"><h2 className="font-display text-xl font-semibold">Received quotations</h2><p className="mt-1 text-xs text-ink/45">Secure documents and extraction state.</p></div><div className="divide-y divide-ink/[0.06]">{request.quotes.map((quote) => <div className="flex items-center gap-3 p-4" key={quote.id}><span className="grid h-10 w-10 place-items-center rounded-xl bg-red-50 text-red-700"><Paperclip size={16} /></span><div className="min-w-0 flex-1"><p className="truncate text-sm font-semibold">{quote.vendor}</p><p className="mt-1 text-[10px] text-ink/40">Quotation {quote.id.slice(0, 8)} · extraction {QUOTE_EXTRACTION_LABELS[quote.status]}</p></div><Badge tone={quote.status === "verified" ? "success" : quote.status === "failed" ? "danger" : "warning"}>{QUOTE_STATUS_LABELS[quote.status]}</Badge></div>)}</div></Card></div> : null}
      {tab === "comparison" ? <div className="mt-6"><VendorComparison budget={request.budget} currency={request.currency} quotes={request.quotes} /></div> : null}
      {tab === "activity" ? <div className="mt-6 grid gap-6 lg:grid-cols-[0.85fr_1.15fr]"><Card className="rounded-2xl p-5 shadow-sm"><WorkflowTimeline demo={demoMode} events={request.timeline} /></Card><Card className="rounded-2xl p-5 shadow-sm"><h2 className="font-display text-xl font-semibold">Latest audit events</h2><div className="mt-5 space-y-4">{request.audit.map((event) => <div className="border-l-2 border-mint pl-4" key={event.id}><div className="flex justify-between gap-3"><p className="text-xs font-semibold">{event.action}</p><time className="text-[10px] text-ink/35">{formatDate(event.timestamp, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</time></div><p className="mt-1 text-xs leading-5 text-ink/50">{event.detail}</p><p className="mt-1 text-[10px] font-semibold text-evergreen">{event.actor}</p></div>)}</div></Card></div> : null}
    </div>
  );
}
