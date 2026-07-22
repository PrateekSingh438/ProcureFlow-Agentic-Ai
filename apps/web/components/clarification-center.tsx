"use client";

import { Check, HelpCircle, MessageSquareText, Send, Sparkles } from "lucide-react";
import { useState } from "react";

import { EmptyState } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/field";
import { type Clarification, formatDate } from "@/lib/procurement";

export function ClarificationCenter({
  clarifications,
  onAnswer,
}: {
  clarifications: Clarification[];
  onAnswer?: (clarificationId: string, answer: string) => Promise<void>;
}) {
  const [items, setItems] = useState(clarifications);
  const [selectedId, setSelectedId] = useState(
    clarifications.find((item) => item.status === "open")?.id ?? clarifications[0]?.id,
  );
  const [answer, setAnswer] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const selected = items.find((item) => item.id === selectedId);

  const submit = async () => {
    if (!selected || !answer.trim()) return;
    setBusy(true);
    setError(undefined);
    try {
      await onAnswer?.(selected.id, answer.trim());
      setItems((current) =>
        current.map((item) =>
          item.id === selected.id
            ? { ...item, status: "answered", answer: answer.trim() }
            : item,
        ),
      );
      setAnswer("");
      setSent(true);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The clarification could not be saved.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <header>
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.17em] text-evergreen/60"><HelpCircle size={14} /> Human input queue</div>
        <h1 className="mt-2 font-display text-3xl font-semibold tracking-tight">Clarification center</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-ink/55">Resolve ambiguity without hiding assumptions. Every answer is added to the request&apos;s audit record.</p>
      </header>

      {sent ? <div className="mt-5 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800" role="status"><Check size={15} /> Clarification saved and evaluation resumed.</div> : null}
      {items.length === 0 ? (
        <div className="mt-7"><EmptyState copy="New questions from requirement and quotation evaluation will appear here." title="No clarification needed" /></div>
      ) : (
        <div className="mt-7 grid gap-5 xl:grid-cols-[0.72fr_1.28fr]">
          <Card className="overflow-hidden rounded-2xl shadow-sm">
            <div className="border-b border-ink/[0.07] px-4 py-3"><p className="text-xs font-semibold">Questions</p><p className="mt-1 text-[10px] text-ink/40">{items.filter((item) => item.status === "open").length} awaiting response</p></div>
            <div className="divide-y divide-ink/[0.06]">
              {items.map((item) => (
                <button className={`w-full p-4 text-left transition hover:bg-evergreen/[0.035] ${selectedId === item.id ? "bg-evergreen/[0.055]" : ""}`} key={item.id} onClick={() => { setSelectedId(item.id); setSent(false); setError(undefined); }} type="button">
                  <div className="flex items-start justify-between gap-3"><span className={`grid h-8 w-8 shrink-0 place-items-center rounded-xl ${item.status === "open" ? "bg-amber-50 text-amber-700" : "bg-emerald-50 text-emerald-700"}`}>{item.status === "open" ? <MessageSquareText size={15} /> : <Check size={15} />}</span><Badge tone={item.status === "open" ? "warning" : "success"}>{item.status === "open" ? "Open" : "Answered"}</Badge></div>
                  <p className="mt-3 text-xs font-semibold leading-5">{item.question}</p><p className="mt-2 text-[10px] text-ink/35">{formatDate(item.requestedAt)}</p>
                </button>
              ))}
            </div>
          </Card>

          {selected ? (
            <Card className="rounded-2xl p-5 shadow-sm sm:p-7">
              <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.14em] text-evergreen/60"><Sparkles size={12} /> Evaluation paused for context</div>
              <h2 className="mt-4 font-display text-2xl font-semibold leading-tight">{selected.question}</h2>
              <div className="mt-5 rounded-2xl border border-ink/[0.07] bg-ink/[0.025] p-4"><p className="text-[10px] font-bold uppercase tracking-wider text-ink/35">Why we&apos;re asking</p><p className="mt-2 text-sm leading-6 text-ink/60">{selected.context}</p></div>
              {selected.status === "answered" ? (
                <div className="mt-5 rounded-2xl border border-emerald-200 bg-emerald-50 p-4"><p className="text-[10px] font-bold uppercase tracking-wider text-emerald-700">Recorded answer</p><p className="mt-2 text-sm leading-6 text-emerald-950">{selected.answer}</p></div>
              ) : onAnswer ? (
                <div className="mt-5">
                  <label className="mb-2 block text-sm font-semibold" htmlFor="clarification-answer">Your decision context</label>
                  <Textarea className="min-h-32" id="clarification-answer" onChange={(event) => setAnswer(event.target.value)} placeholder="Explain what the evaluation should treat as acceptable…" value={answer} />
                  {error ? <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800" role="alert">{error}</div> : null}
                  <div className="mt-3 flex justify-end"><Button disabled={!answer.trim()} loading={busy} onClick={() => void submit()} variant="primary">Save answer &amp; resume <Send size={15} /></Button></div>
                  <p className="mt-3 text-[10px] leading-4 text-ink/40">This response becomes an immutable audit event. ProcureFlow stores the decision, not private reasoning.</p>
                </div>
              ) : (
                <div className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-4" role="status">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-amber-800">Awaiting authenticated vendor response</p>
                  <p className="mt-2 text-sm leading-6 text-amber-950">This question must be answered through the authenticated vendor channel. Manager-entered text is not accepted here as a vendor response.</p>
                </div>
              )}
            </Card>
          ) : null}
        </div>
      )}
    </div>
  );
}
