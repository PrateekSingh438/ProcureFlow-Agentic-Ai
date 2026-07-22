"use client";

import { ArrowLeft, ArrowRight, Check, GripVertical, Plus, Sparkles, Trash2, WandSparkles, X } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { FieldError, Input, Label, Textarea } from "@/components/ui/field";
import type { ProcurementRequest, Requirement } from "@/lib/procurement";

type CreatePayload = Pick<ProcurementRequest, "title" | "description" | "budget" | "currency" | "dueDate" | "requirements">;

const seededBrief = "We need 42 engineering laptops with at least 32 GB memory, 3-year next-business-day support, and EPEAT Gold preferred. Delivery before August 12. Budget is $128,000.";

const seededRequirements: Requirement[] = [
  { id: "new-r1", label: "Quantity", value: "42 units", importance: "required" },
  { id: "new-r2", label: "Memory", value: "32 GB minimum", importance: "required" },
  { id: "new-r3", label: "Support", value: "3-year next-business-day", importance: "required" },
  { id: "new-r4", label: "Sustainability", value: "EPEAT Gold", importance: "preferred" },
];

function requirementsFromBrief(brief: string): Requirement[] {
  const clauses = brief
    .split(/[.;\n]+/)
    .map((value) => value.trim())
    .filter((value) => value.length >= 3)
    .slice(0, 12);
  return clauses.map((value, index) => ({
    id: `new-r${index + 1}`,
    label: `Brief clause ${index + 1}`,
    value,
    importance: /\b(must|required|at least|minimum|before|no later than)\b/i.test(value)
      ? "required"
      : "preferred",
  }));
}

export function CreateRequest({ onClose, onSubmit, demoMode = false }: { onClose: () => void; onSubmit: (payload: CreatePayload) => Promise<void>; demoMode?: boolean }) {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [brief, setBrief] = useState(demoMode ? seededBrief : "");
  const [title, setTitle] = useState(demoMode ? "Engineering laptops · Q3 refresh" : "");
  const [budget, setBudget] = useState(demoMode ? "128000" : "");
  const [currency, setCurrency] = useState("USD");
  const [dueDate, setDueDate] = useState(demoMode ? "2026-08-12" : "");
  const [requirements, setRequirements] = useState<Requirement[]>([]);
  const [extracting, setExtracting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string>();

  const valid = useMemo(
    () => title.trim().length > 2 && Number(budget) > 0 && /^[A-Z]{3}$/.test(currency) && Boolean(dueDate),
    [budget, currency, dueDate, title],
  );

  const extract = () => {
    if (!brief.trim()) { setError("Describe what you need before extracting requirements."); return; }
    setError(undefined);
    setExtracting(true);
    window.setTimeout(() => {
      setRequirements(demoMode ? seededRequirements : requirementsFromBrief(brief));
      setExtracting(false);
      setStep(2);
    }, 700);
  };

  const updateRequirement = (id: string, field: "label" | "value" | "importance", value: string) => {
    setRequirements((items) => items.map((item) => item.id === id ? { ...item, [field]: value } as Requirement : item));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!valid || requirements.length === 0) { setError("Complete the request details and retain at least one requirement."); return; }
    setSaving(true);
    try {
      await onSubmit({ title: title.trim(), description: brief.trim(), budget: Number(budget), currency, dueDate: new Date(`${dueDate}T17:00:00Z`).toISOString(), requirements });
      setStep(3);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The request could not be created.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div aria-labelledby="create-request-title" aria-modal="true" className="fixed inset-0 z-50 overflow-y-auto bg-ink/45 p-0 backdrop-blur-sm sm:p-5" role="dialog">
      <div className="mx-auto min-h-full max-w-4xl bg-canvas sm:min-h-0 sm:rounded-[2rem] sm:shadow-2xl">
        <header className="sticky top-0 z-10 flex items-center gap-4 border-b border-ink/[0.08] bg-canvas/95 px-5 py-4 backdrop-blur sm:rounded-t-[2rem] sm:px-7">
          {step === 2 ? <button aria-label="Back to request brief" className="rounded-xl p-2 hover:bg-ink/[0.05]" onClick={() => setStep(1)} type="button"><ArrowLeft size={19} /></button> : <span className="grid h-9 w-9 place-items-center rounded-xl bg-evergreen text-white"><Sparkles size={16} /></span>}
          <div className="flex-1"><p className="text-[10px] font-bold uppercase tracking-[0.16em] text-evergreen/60">New procurement request</p><h1 className="font-display text-lg font-semibold" id="create-request-title">{step === 1 ? "Describe the need" : step === 2 ? "Review requirements" : "Request created"}</h1></div>
          <button aria-label="Close create request" className="rounded-xl p-2 text-ink/45 hover:bg-ink/[0.05] hover:text-ink" onClick={onClose} type="button"><X size={20} /></button>
        </header>

        <div className="px-5 py-6 sm:px-8 sm:py-8">
          <ol aria-label="Request creation progress" className="mb-8 grid grid-cols-3 gap-2">
            {["Brief", "Requirements", "Ready"].map((label, index) => <li className="flex items-center gap-2" key={label}><span className={`grid h-6 w-6 place-items-center rounded-full text-[10px] font-bold ${step > index + 1 ? "bg-evergreen text-white" : step === index + 1 ? "bg-evergreen text-white ring-4 ring-mint/25" : "bg-ink/[0.07] text-ink/35"}`}>{step > index + 1 ? <Check size={12} /> : index + 1}</span><span className={`hidden text-xs font-semibold sm:block ${step === index + 1 ? "text-ink" : "text-ink/35"}`}>{label}</span><span className="h-px flex-1 bg-ink/10 last:hidden" /></li>)}
          </ol>

          {step === 1 ? (
            <div className="grid gap-7 lg:grid-cols-[1.3fr_0.7fr]">
              <div>
                <Label htmlFor="request-brief">What do you need?</Label>
                <Textarea className="min-h-52 text-base leading-7" id="request-brief" onChange={(event) => setBrief(event.target.value)} value={brief} />
                <p className="mt-2 flex items-center gap-1.5 text-xs text-ink/40"><WandSparkles size={13} /> Add quantity, must-have specifications, budget, and timing for a stronger extraction.</p>
                <FieldError>{error}</FieldError>
                <Button className="mt-6" loading={extracting} onClick={extract} variant="primary"><WandSparkles size={16} /> Extract requirements</Button>
              </div>
              <aside className="rounded-2xl border border-evergreen/10 bg-evergreen/[0.045] p-5">
                <p className="text-xs font-bold uppercase tracking-[0.15em] text-evergreen/65">What happens next</p>
                <ol className="mt-5 space-y-5">
                  {["Key facts become editable fields", "Required and preferred terms stay distinct", "Nothing is sent to vendors without approval"].map((copy, index) => <li className="flex gap-3 text-sm leading-6 text-ink/65" key={copy}><span className="grid h-6 w-6 shrink-0 place-items-center rounded-lg bg-white text-[10px] font-bold text-evergreen shadow-sm">0{index + 1}</span>{copy}</li>)}
                </ol>
              </aside>
            </div>
          ) : null}

          {step === 2 ? (
            <form onSubmit={submit}>
              <div className="grid gap-5 sm:grid-cols-2">
                <div className="sm:col-span-2"><Label htmlFor="request-title">Request title</Label><Input id="request-title" onChange={(event) => setTitle(event.target.value)} value={title} /></div>
                <div><Label htmlFor="request-budget">Budget amount</Label><Input id="request-budget" min="1" onChange={(event) => setBudget(event.target.value)} type="number" value={budget} /></div>
                <div><Label htmlFor="request-currency">Currency</Label><Input id="request-currency" maxLength={3} onChange={(event) => setCurrency(event.target.value.toUpperCase())} value={currency} /></div>
                <div><Label htmlFor="request-due">Required by</Label><Input id="request-due" onChange={(event) => setDueDate(event.target.value)} type="date" value={dueDate} /></div>
              </div>
              <div className="mt-7 flex items-center justify-between"><div><h2 className="font-display text-lg font-semibold">Extracted requirements</h2><p className="mt-1 text-xs text-ink/45">Review every field before creating the request.</p></div><Button onClick={() => setRequirements((items) => [...items, { id: `new-${Date.now()}`, label: "", value: "", importance: "preferred" }])}><Plus size={15} /> Add</Button></div>
              <div className="mt-4 space-y-3">
                {requirements.map((requirement) => (
                  <div className="grid items-center gap-2 rounded-2xl border border-ink/10 bg-white p-3 sm:grid-cols-[auto_0.7fr_1.3fr_auto_auto]" key={requirement.id}>
                    <GripVertical className="hidden text-ink/20 sm:block" size={16} />
                    <Input aria-label={`${requirement.label || "New"} requirement name`} onChange={(event) => updateRequirement(requirement.id, "label", event.target.value)} value={requirement.label} />
                    <Input aria-label={`${requirement.label || "New"} requirement value`} onChange={(event) => updateRequirement(requirement.id, "value", event.target.value)} value={requirement.value} />
                    <select aria-label={`${requirement.label || "New"} importance`} className="h-11 rounded-xl border border-ink/15 bg-white px-3 text-xs font-semibold outline-none focus:border-evergreen" onChange={(event) => updateRequirement(requirement.id, "importance", event.target.value)} value={requirement.importance}><option value="required">Required</option><option value="preferred">Preferred</option></select>
                    <button aria-label={`Remove ${requirement.label || "requirement"}`} className="grid h-10 w-10 place-items-center rounded-xl text-ink/35 hover:bg-red-50 hover:text-red-700" onClick={() => setRequirements((items) => items.filter((item) => item.id !== requirement.id))} type="button"><Trash2 size={16} /></button>
                  </div>
                ))}
              </div>
              <FieldError>{error}</FieldError>
              <div className="mt-7 flex flex-col-reverse justify-end gap-3 sm:flex-row"><Button onClick={() => setStep(1)}>Back</Button><Button loading={saving} type="submit" variant="primary">Create secure request <ArrowRight size={16} /></Button></div>
            </form>
          ) : null}

          {step === 3 ? (
            <div className="mx-auto max-w-lg py-10 text-center"><span className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-emerald-100 text-emerald-700"><Check size={28} /></span><h2 className="mt-6 font-display text-3xl font-semibold tracking-tight">Ready for quotations</h2><p className="mt-3 text-sm leading-6 text-ink/55">Your request is saved as a draft. Open it to upload secured quotation PDFs.</p><Button className="mt-7" onClick={onClose} variant="primary">Open request <ArrowRight size={16} /></Button></div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
