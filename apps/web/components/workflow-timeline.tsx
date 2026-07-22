"use client";

import { Check, Circle, Radio, RefreshCw, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import type { StreamState } from "@/lib/workflow-stream";
import { type TimelineEvent, formatDate } from "@/lib/procurement";

const streamCopy: Record<StreamState, string> = { connecting: "Connecting", live: "Live", reconnecting: "Reconnecting", polling: "Polling fallback", offline: "Offline" };

export function WorkflowTimeline({ events, demo = true }: { events: TimelineEvent[]; demo?: boolean }) {
  const [stream, setStream] = useState<StreamState>("connecting");
  useEffect(() => {
    const timer = window.setTimeout(() => setStream(demo ? "live" : "polling"), 350);
    return () => window.clearTimeout(timer);
  }, [demo]);

  return (
    <section aria-labelledby="workflow-heading">
      <div className="flex items-center justify-between"><div><h2 className="font-display text-xl font-semibold" id="workflow-heading">Workflow timeline</h2><p className="mt-1 text-xs text-ink/45">Every event is timestamped and attributable.</p></div><Badge tone={stream === "live" ? "success" : stream === "offline" ? "danger" : "warning"}>{stream === "live" ? <Radio className="mr-1 animate-pulse" size={11} /> : <RefreshCw className="mr-1" size={11} />}{streamCopy[stream]}{demo ? " · demo" : ""}</Badge></div>
      <ol className="mt-6">
        {events.map((event, index) => <li className="relative grid grid-cols-[2rem_1fr] gap-3 pb-6 last:pb-0" key={event.id}>{index < events.length - 1 ? <span className="absolute bottom-0 left-[0.95rem] top-8 w-px bg-ink/10" /> : null}<span className={`relative z-[1] grid h-8 w-8 place-items-center rounded-full border-4 border-canvas ${event.stage === "complete" ? "bg-evergreen text-white" : event.stage === "active" ? "bg-mint text-ink ring-4 ring-mint/20" : event.stage === "warning" ? "bg-amber-100 text-amber-800" : "bg-white text-ink/25"}`}>{event.stage === "complete" ? <Check size={13} /> : event.stage === "warning" ? <TriangleAlert size={12} /> : <Circle fill="currentColor" size={8} />}</span><div className="pt-1"><div className="flex flex-wrap items-center justify-between gap-2"><p className="text-sm font-semibold">{event.title}</p><time className="text-[10px] text-ink/35" dateTime={event.timestamp}>{formatDate(event.timestamp, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</time></div><p className="mt-1 text-xs leading-5 text-ink/50">{event.description}</p><p className="mt-1.5 text-[10px] font-semibold text-evergreen/65">{event.actor}</p></div></li>)}
      </ol>
      <p className="mt-5 rounded-xl border border-ink/10 bg-white/50 px-3 py-2 text-[10px] leading-4 text-ink/45">{demo ? "This seeded timeline is illustrative and performs no external action." : "Authenticated polling refreshes the workspace periodically and after workflow actions."}</p>
    </section>
  );
}
