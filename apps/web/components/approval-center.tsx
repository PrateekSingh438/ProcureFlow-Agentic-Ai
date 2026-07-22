"use client";

import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckSquare2,
  FileCheck2,
  ShieldCheck,
  ThumbsDown,
  X,
} from "lucide-react";
import { useState } from "react";

import { EmptyState } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/field";
import { type ProcurementRequest, type Recommendation, formatMoney } from "@/lib/procurement";

type Decision = "approved" | "rejected";

type ApprovalAction = Recommendation & {
  outcome: "recommend_vendor";
  vendorId: string;
  vendor: string;
  quotationId: string;
  amount: number;
  currency: string;
  finalScore: number;
};

function isApprovalAction(recommendation: Recommendation | null): recommendation is ApprovalAction {
  return Boolean(
    recommendation?.outcome === "recommend_vendor" &&
      recommendation.vendorId &&
      recommendation.vendor &&
      recommendation.quotationId &&
      recommendation.amount !== null &&
      recommendation.currency &&
      recommendation.finalScore !== null,
  );
}

export function ApprovalCenter({
  request,
  onDecision,
}: {
  request: ProcurementRequest;
  onDecision: (decision: Decision, note: string) => Promise<void>;
}) {
  const [dialog, setDialog] = useState<Decision>();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [complete, setComplete] = useState<Decision>();
  const [error, setError] = useState("");
  const recommendation = request.recommendation;
  const recordedDecision = complete ??
    (request.status === "approved" || request.status === "rejected" ? request.status : undefined);

  const decide = async () => {
    if (!dialog || (dialog === "rejected" && !note.trim())) return;
    setBusy(true);
    setError("");
    try {
      await onDecision(dialog, note.trim());
      setComplete(dialog);
      setDialog(undefined);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The decision could not be recorded.");
    } finally {
      setBusy(false);
    }
  };

  if (recordedDecision) {
    return (
      <div>
        <header><h1 className="font-display text-3xl font-semibold">Approval center</h1></header>
        <Card className="mx-auto mt-12 max-w-xl rounded-3xl p-9 text-center">
          <span className={`mx-auto grid h-16 w-16 place-items-center rounded-full ${recordedDecision === "approved" ? "bg-emerald-100 text-emerald-700" : "bg-red-100 text-red-700"}`}>
            {recordedDecision === "approved" ? <Check size={28} /> : <ThumbsDown size={25} />}
          </span>
          <h2 className="mt-5 font-display text-2xl font-semibold">Decision recorded</h2>
          <p className="mt-3 text-sm leading-6 text-ink/55">
            This request was {recordedDecision}. The decision is available in the request audit trail.
          </p>
          <Badge className="mt-5" tone={recordedDecision === "approved" ? "success" : "danger"}>
            No vendor message or financial commitment was sent
          </Badge>
        </Card>
      </div>
    );
  }

  if (!isApprovalAction(recommendation)) {
    return (
      <div>
        <header><h1 className="font-display text-3xl font-semibold">Approval center</h1></header>
        <Card className="mt-7 rounded-2xl p-5 shadow-sm">
          <EmptyState
            copy={recommendation?.reason ?? "The workflow has not recorded an approval-ready recommendation."}
            title={recommendation?.outcome === "insufficient_evidence" ? "More evidence is required" : "No recommendation available"}
          />
        </Card>
      </div>
    );
  }

  const recommendedQuote = request.quotes.find((quote) => quote.id === recommendation.quotationId);
  const budgetDifference = recommendation.currency === request.currency
    ? request.budget - recommendation.amount
    : null;
  const reviewFacts = [
    ["Requirements", `${request.requirements.length} captured`],
    ["Evidence", `${recommendedQuote?.evidence.length ?? 0} ${(recommendedQuote?.evidence.length ?? 0) === 1 ? "source link" : "source links"}`],
    ["Quotation", recommendation.quotationId],
  ];

  return (
    <div>
      <header>
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.17em] text-evergreen/60"><CheckSquare2 size={14} /> Decision ready</div>
        <h1 className="mt-2 font-display text-3xl font-semibold tracking-tight">Approval center</h1>
        <p className="mt-2 text-sm text-ink/55">Review the recorded requirements, evidence, and risks before you act.</p>
      </header>
      <div className="mt-7 grid gap-5 xl:grid-cols-[1.3fr_0.7fr]">
        <Card className="overflow-hidden rounded-2xl shadow-sm">
          <div className="flex flex-col gap-4 border-b border-ink/[0.07] p-5 sm:flex-row sm:items-start sm:justify-between sm:p-6">
            <div>
              <div className="flex flex-wrap items-center gap-2"><Badge tone="warning">Awaiting approval</Badge><span className="text-[10px] font-bold uppercase tracking-wider text-ink/35">{request.reference}</span></div>
              <h2 className="mt-3 font-display text-2xl font-semibold">{request.title}</h2>
              <p className="mt-2 text-xs text-ink/45">Requested by {request.owner} · {request.category}</p>
            </div>
            <div className="sm:text-right"><p className="text-[10px] uppercase tracking-wider text-ink/35">Budget</p><p className="mt-1 font-display text-2xl font-semibold">{formatMoney(request.budget, request.currency)}</p></div>
          </div>
          <div className="p-5 sm:p-6">
            <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-evergreen/60">Server-recorded recommendation</p>
            <div className="mt-3 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
              <div>
                <h3 className="font-display text-2xl font-semibold">{recommendation.vendor}</h3>
                <p className="mt-1 text-sm text-ink/50">
                  {formatMoney(recommendation.amount, recommendation.currency)}
                  {budgetDifference !== null ? ` · ${formatMoney(Math.abs(budgetDifference), recommendation.currency)} ${budgetDifference >= 0 ? "under" : "over"} budget` : " · budget uses a different currency"}
                </p>
              </div>
              <div className="rounded-2xl bg-evergreen px-4 py-3 text-white"><p className="text-[9px] uppercase tracking-wider text-white/50">Final score</p><p className="font-display text-2xl font-semibold">{recommendation.finalScore}<span className="text-xs text-white/45"> / 100</span></p></div>
            </div>
            <div className="mt-6 grid gap-3 sm:grid-cols-3">
              {reviewFacts.map(([label, value]) => <div className="rounded-xl border border-ink/[0.07] bg-ink/[0.02] p-3" key={label}><p className="text-[10px] text-ink/40">{label}</p><p className="mt-1 text-xs font-semibold">{value}</p></div>)}
            </div>
            {recommendedQuote?.risks.length ? (
              <div className="mt-6 rounded-2xl border border-amber-200 bg-amber-50 p-4">
                <p className="flex items-center gap-2 text-xs font-semibold text-amber-900"><AlertTriangle size={15} /> Risks to acknowledge</p>
                <ul className="mt-2 space-y-1 text-xs leading-5 text-amber-900/65">
                  {recommendedQuote.risks.map((risk) => <li key={risk}>• {risk}</li>)}
                </ul>
              </div>
            ) : (
              <div className="mt-6 rounded-2xl border border-emerald-200 bg-emerald-50 p-4"><p className="flex items-center gap-2 text-xs font-semibold text-emerald-900"><ShieldCheck size={15} /> No risks are recorded on this offer</p></div>
            )}
          </div>
          <div className="flex flex-col gap-3 border-t border-ink/[0.07] bg-ink/[0.02] p-5 sm:flex-row sm:justify-end">
            <Button onClick={() => setDialog("rejected")}><ThumbsDown size={15} /> Reject</Button>
            <Button onClick={() => setDialog("approved")} variant="primary"><Check size={15} /> Approve recommendation</Button>
          </div>
        </Card>

        <div className="space-y-5">
          <Card className="rounded-2xl p-5 shadow-sm">
            <p className="flex items-center gap-2 text-xs font-semibold"><ShieldCheck className="text-evergreen" size={16} /> Approval boundary</p>
            <ul className="mt-4 space-y-3">
              {["Records this decision and approver", "Creates a purchase-order draft after approval", "Does not email vendors", "Does not create a financial commitment"].map((copy) => <li className="flex gap-2 text-xs leading-5 text-ink/55" key={copy}><span className="mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full bg-ink/[0.07] text-ink/40"><Check size={10} /></span>{copy}</li>)}
            </ul>
          </Card>
          <Card className="rounded-2xl p-5 shadow-sm">
            <p className="flex items-center gap-2 text-xs font-semibold"><FileCheck2 className="text-evergreen" size={16} /> Review reminders</p>
            <div className="mt-4 space-y-3">
              {["Review the budget", "Review mandatory requirements", "Inspect source evidence", "Acknowledge recorded risks"].map((copy) => <p className="flex items-center gap-2 text-xs text-ink/60" key={copy}><span className="grid h-4 w-4 place-items-center rounded-full bg-ink/[0.06] text-ink/40"><Check size={10} /></span>{copy}</p>)}
            </div>
          </Card>
        </div>
      </div>

      {dialog ? (
        <div aria-labelledby="decision-title" aria-modal="true" className="fixed inset-0 z-[60] grid place-items-center bg-ink/45 p-4 backdrop-blur-sm" role="dialog">
          <div className="w-full max-w-lg rounded-3xl bg-canvas p-6 shadow-2xl">
            <div className="flex items-start justify-between"><span className={`grid h-11 w-11 place-items-center rounded-2xl ${dialog === "approved" ? "bg-emerald-100 text-emerald-700" : "bg-red-100 text-red-700"}`}>{dialog === "approved" ? <Check size={20} /> : <ThumbsDown size={19} />}</span><button aria-label="Close decision dialog" className="rounded-xl p-2 hover:bg-ink/[0.05]" onClick={() => setDialog(undefined)} type="button"><X size={19} /></button></div>
            <h2 className="mt-5 font-display text-2xl font-semibold" id="decision-title">{dialog === "approved" ? "Approve this recommendation?" : "Reject this recommendation?"}</h2>
            <p className="mt-2 text-sm leading-6 text-ink/55">Your decision is final for this workflow step and will be added to the audit record.</p>
            <label className="mb-2 mt-5 block text-sm font-semibold" htmlFor="decision-note">{dialog === "rejected" ? "Reason for rejection (required)" : "Approval note (optional)"}</label>
            <Textarea className="min-h-24" id="decision-note" onChange={(event) => setNote(event.target.value)} placeholder={dialog === "rejected" ? "Explain what must change before reconsideration…" : "Add context for the audit record…"} value={note} />
            {error ? <p className="mt-3 text-xs font-medium text-red-700" role="alert">{error}</p> : null}
            <div className="mt-5 flex flex-col-reverse gap-3 sm:flex-row sm:justify-end"><Button onClick={() => setDialog(undefined)}>Cancel</Button><Button disabled={dialog === "rejected" && !note.trim()} loading={busy} onClick={() => void decide()} variant={dialog === "approved" ? "primary" : "danger"}>{dialog === "approved" ? "Confirm approval" : "Confirm rejection"}<ArrowRight size={15} /></Button></div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
