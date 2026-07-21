"use client";

import { useQuery } from "@tanstack/react-query";
import { Check, Database, RefreshCw, Server, TriangleAlert, Wifi } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { fetchHealthReport } from "@/lib/health";

const dependencyIcons = {
  postgresql: Database,
  redis: Wifi,
} as const;

export function ServiceReadiness() {
  const query = useQuery({
    queryKey: ["platform-health"],
    queryFn: fetchHealthReport,
    refetchInterval: 15_000,
  });

  const report = query.data;
  const ready = report?.status === "ok";

  return (
    <Card className="relative overflow-hidden p-6 sm:p-8">
      <div className="absolute right-0 top-0 h-40 w-40 translate-x-16 -translate-y-16 rounded-full bg-mint/20 blur-3xl" />
      <div className="relative flex flex-col gap-7">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="mb-2 text-xs font-bold uppercase tracking-[0.18em] text-evergreen/80">Platform readiness</p>
            <h2
              aria-atomic="true"
              aria-live="polite"
              className="font-display text-2xl font-semibold tracking-[-0.03em] text-ink"
            >
              {query.isPending ? "Checking services" : ready ? "All systems ready" : "Services need attention"}
            </h2>
          </div>
          <span
            className={`grid h-11 w-11 shrink-0 place-items-center rounded-2xl ${
              ready ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"
            }`}
          >
            {ready ? <Check aria-hidden="true" size={20} /> : <Server aria-hidden="true" size={20} />}
          </span>
        </div>

        {query.isPending ? (
          <div className="grid gap-3 sm:grid-cols-2" data-testid="health-loading">
            {[0, 1].map((item) => (
              <div className="h-[86px] animate-pulse rounded-2xl bg-ink/[0.05]" key={item} />
            ))}
          </div>
        ) : query.isError || !report ? (
          <div className="rounded-2xl border border-amber-700/15 bg-amber-50 p-4 text-sm text-amber-950">
            <div className="flex gap-3">
              <TriangleAlert className="mt-0.5 shrink-0" aria-hidden="true" size={18} />
              <div>
                <p className="font-semibold">Readiness check unavailable</p>
                <p className="mt-1 text-amber-900/75">The API or one of its dependencies is still starting. Retry in a moment.</p>
              </div>
            </div>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {report.dependencies.map((dependency) => {
              const Icon = dependencyIcons[dependency.name as keyof typeof dependencyIcons] ?? Server;
              return (
                <div className="flex items-center gap-3 rounded-2xl border border-ink/[0.07] bg-canvas/65 p-4" key={dependency.name}>
                  <span className="grid h-10 w-10 place-items-center rounded-xl bg-paper text-evergreen shadow-sm">
                    <Icon aria-hidden="true" size={18} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold capitalize text-ink">{dependency.name}</p>
                    <p className="text-xs text-ink/70">
                      {dependency.detail ?? `${dependency.latency_ms.toFixed(1)} ms response`}
                    </p>
                  </div>
                  <Badge tone={dependency.status === "ok" ? "success" : "warning"}>{dependency.status}</Badge>
                </div>
              );
            })}
          </div>
        )}

        <div className="flex flex-col gap-3 border-t border-ink/[0.08] pt-5 text-xs text-ink/70 sm:flex-row sm:items-center sm:justify-between">
          <span>
            {report ? `${report.environment} · v${report.version}` : "Automatic checks every 15 seconds"}
          </span>
          <Button aria-label="Refresh platform health" disabled={query.isFetching} onClick={() => void query.refetch()}>
            <RefreshCw className={query.isFetching ? "animate-spin" : ""} aria-hidden="true" size={15} />
            Refresh
          </Button>
        </div>
      </div>
    </Card>
  );
}
