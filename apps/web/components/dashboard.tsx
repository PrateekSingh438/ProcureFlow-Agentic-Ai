"use client";

import {
  CalendarClock,
  CheckCircle2,
  ChevronRight,
  Clock3,
  FileStack,
  HelpCircle,
  Plus,
  Sparkles,
} from "lucide-react";

import { EmptyState } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  type ProcurementRequest,
  STATUS_LABELS,
  type Workspace,
  formatDate,
  formatMoney,
} from "@/lib/procurement";
import { cn } from "@/lib/utils";

const statusTone = {
  draft: "neutral",
  collecting_quotes: "info",
  evaluating: "info",
  needs_clarification: "warning",
  awaiting_approval: "warning",
  approved: "success",
  rejected: "danger",
  manual_review: "warning",
  failed: "danger",
} as const;

type DashboardProps = {
  user: Workspace["user"];
  requests: ProcurementRequest[];
  onOpen: (id: string) => void;
  onCreate: () => void;
  now?: Date;
};

function greetingFor(date: Date) {
  const hour = date.getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

function requestDeadline(request: ProcurementRequest) {
  const timestamp = new Date(request.dueDate).getTime();
  return Number.isFinite(timestamp) ? timestamp : Number.POSITIVE_INFINITY;
}

export function Dashboard({ user, requests, onOpen, onCreate, now = new Date() }: DashboardProps) {
  const active = requests.filter((request) => !["approved", "rejected"].includes(request.status));
  const awaitingApproval = requests.filter((request) => request.status === "awaiting_approval");
  const openClarifications = requests.reduce(
    (total, request) => total + request.clarifications.filter((item) => item.status === "open").length,
    0,
  );
  const quotationCount = requests.reduce((total, request) => total + request.quotes.length, 0);
  const requestsWithQuotes = requests.filter((request) => request.quotes.length > 0).length;
  const clarificationRequests = requests.filter((request) =>
    request.clarifications.some((item) => item.status === "open"),
  ).length;
  const readyRequest = awaitingApproval.find(
    (request) => request.recommendation?.outcome === "recommend_vendor",
  );
  const recommendation = readyRequest?.recommendation?.outcome === "recommend_vendor"
    ? readyRequest.recommendation
    : undefined;
  const deadlines = [...active]
    .filter((request) => Number.isFinite(requestDeadline(request)))
    .sort((left, right) => requestDeadline(left) - requestDeadline(right))
    .slice(0, 3);
  const firstName = user.name.trim().split(/\s+/)[0] || "there";
  const decisionCopy = awaitingApproval.length
    ? `${awaitingApproval.length} ${awaitingApproval.length === 1 ? "decision needs" : "decisions need"} your attention.`
    : "No approval decisions are waiting.";

  return (
    <div>
      <header className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.18em] text-evergreen/65">
            <Sparkles size={14} />
            {formatDate(now.toISOString(), { weekday: "long", month: "long", day: "numeric" })}
          </div>
          <h1 className="mt-2 font-display text-3xl font-semibold tracking-[-0.045em] sm:text-4xl">
            {greetingFor(now)}, {firstName}.
          </h1>
          <p className="mt-2 text-sm text-ink/55">{decisionCopy}</p>
        </div>
        <Button className="w-fit" onClick={onCreate} variant="primary">
          <Plus size={16} /> Create request
        </Button>
      </header>

      <section aria-label="Procurement summary" className="mt-7 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          {
            label: "Active requests",
            value: String(active.length),
            detail: `${requests.length} total ${requests.length === 1 ? "request" : "requests"}`,
            icon: FileStack,
            tone: "bg-blue-50 text-blue-700",
          },
          {
            label: "Awaiting approval",
            value: String(awaitingApproval.length),
            detail: awaitingApproval.length
              ? `${awaitingApproval.reduce((total, request) => total + request.quotes.length, 0)} quotations in review`
              : "No decisions pending",
            icon: Clock3,
            tone: "bg-amber-50 text-amber-700",
          },
          {
            label: "Open clarifications",
            value: String(openClarifications),
            detail: openClarifications
              ? `Across ${clarificationRequests} ${clarificationRequests === 1 ? "request" : "requests"}`
              : "No responses outstanding",
            icon: HelpCircle,
            tone: "bg-violet-50 text-violet-700",
          },
          {
            label: "Quotations received",
            value: String(quotationCount),
            detail: quotationCount
              ? `Across ${requestsWithQuotes} ${requestsWithQuotes === 1 ? "request" : "requests"}`
              : "No quotations uploaded",
            icon: CalendarClock,
            tone: "bg-emerald-50 text-emerald-700",
          },
        ].map(({ label, value, detail, icon: Icon, tone }) => (
          <Card className="rounded-2xl p-4 shadow-sm" key={label}>
            <span className={cn("grid h-9 w-9 place-items-center rounded-xl", tone)}>
              <Icon size={17} />
            </span>
            <p className="mt-5 font-display text-2xl font-semibold tracking-tight">{value}</p>
            <p className="mt-1 text-xs font-medium text-ink/55">{label}</p>
            <p className="mt-3 text-[11px] text-ink/40">{detail}</p>
          </Card>
        ))}
      </section>

      <div className="mt-6 grid gap-6 xl:grid-cols-[1.45fr_0.55fr]">
        <Card className="overflow-hidden rounded-2xl shadow-sm">
          <div className="border-b border-ink/[0.07] px-5 py-4">
            <h2 className="font-display text-lg font-semibold">Procurement requests</h2>
            <p className="mt-0.5 text-xs text-ink/45">
              {requests.length} {requests.length === 1 ? "request" : "requests"} in this workspace
            </p>
          </div>
          {requests.length === 0 ? (
            <div className="p-5">
              <EmptyState
                action={<Button onClick={onCreate}><Plus size={15} /> Create first request</Button>}
                copy="Create a request to begin collecting and evaluating vendor evidence."
                title="No procurement requests yet"
              />
            </div>
          ) : (
            <div className="divide-y divide-ink/[0.06]">
              {requests.map((request) => (
                <button
                  className="group grid w-full gap-3 px-5 py-4 text-left transition hover:bg-evergreen/[0.035] sm:grid-cols-[minmax(0,1fr)_auto_auto] sm:items-center"
                  key={request.id}
                  onClick={() => onOpen(request.id)}
                  type="button"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] font-bold uppercase tracking-[0.13em] text-ink/35">{request.reference}</span>
                      <Badge tone={statusTone[request.status]}>{STATUS_LABELS[request.status]}</Badge>
                    </div>
                    <p className="mt-2 truncate text-sm font-semibold group-hover:text-evergreen">{request.title}</p>
                    <p className="mt-1 text-xs text-ink/40">
                      {request.owner} · due {formatDate(request.dueDate, { month: "short", day: "numeric" })}
                    </p>
                  </div>
                  <div className="sm:w-28">
                    <div className="mb-1 flex justify-between text-[10px] text-ink/40"><span>Progress</span><span>{request.progress}%</span></div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-ink/[0.07]"><div className="h-full rounded-full bg-evergreen" style={{ width: `${request.progress}%` }} /></div>
                  </div>
                  <ChevronRight className="text-ink/25 transition group-hover:translate-x-0.5 group-hover:text-evergreen" size={17} />
                </button>
              ))}
            </div>
          )}
        </Card>

        <div className="space-y-5">
          <Card className="overflow-hidden rounded-2xl bg-evergreen p-5 text-white shadow-sm">
            {readyRequest && recommendation ? (
              <>
                <div className="flex items-center gap-2 text-xs font-semibold text-mint"><CheckCircle2 size={15} /> Ready for decision</div>
                <h2 className="mt-5 font-display text-xl font-semibold leading-tight">{readyRequest.title}</h2>
                <p className="mt-2 text-xs leading-5 text-white/55">
                  {recommendation.vendor ?? "The selected vendor"} is the workflow&apos;s recorded action for quotation {recommendation.quotationId ?? "pending"}.
                </p>
                <div className="mt-5 flex items-end justify-between border-t border-white/10 pt-4">
                  <div>
                    <p className="text-[10px] uppercase tracking-wider text-white/40">Recommended action</p>
                    <p className="mt-1 font-display text-lg font-semibold">
                      {recommendation.amount !== null && recommendation.currency
                        ? formatMoney(recommendation.amount, recommendation.currency)
                        : "Amount pending"}
                    </p>
                    <p className="mt-1 text-[10px] text-white/45">
                      {recommendation.finalScore !== null ? `${recommendation.finalScore} / 100 final score` : "Score pending"}
                    </p>
                  </div>
                  <button
                    aria-label={`Review ${readyRequest.reference}: ${readyRequest.title}`}
                    className="grid h-10 w-10 place-items-center rounded-xl bg-mint text-ink transition hover:scale-105"
                    onClick={() => onOpen(readyRequest.id)}
                    type="button"
                  >
                    <ChevronRight size={18} />
                  </button>
                </div>
              </>
            ) : (
              <>
                <div className="flex items-center gap-2 text-xs font-semibold text-mint"><CheckCircle2 size={15} /> Decision queue</div>
                <h2 className="mt-5 font-display text-xl font-semibold leading-tight">No recommendation ready</h2>
                <p className="mt-2 text-xs leading-5 text-white/55">A recommendation will appear here when an evaluated request reaches approval.</p>
              </>
            )}
          </Card>

          <Card className="rounded-2xl p-5 shadow-sm">
            <h2 className="font-display text-base font-semibold">Next deadlines</h2>
            {deadlines.length ? (
              <div className="mt-4 space-y-4">
                {deadlines.map((request) => (
                  <div className="flex gap-3" key={request.id}>
                    <span className="grid h-9 min-w-9 shrink-0 place-items-center rounded-xl bg-ink/[0.04] px-2 text-[10px] font-bold text-ink/60">
                      {formatDate(request.dueDate, { month: "short", day: "numeric" })}
                    </span>
                    <div className="min-w-0"><p className="truncate text-xs font-semibold">{request.title}</p><p className="mt-1 text-[11px] text-ink/40">{STATUS_LABELS[request.status]} · {request.owner}</p></div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="mt-4 text-xs leading-5 text-ink/45">No active request deadlines are available.</p>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
