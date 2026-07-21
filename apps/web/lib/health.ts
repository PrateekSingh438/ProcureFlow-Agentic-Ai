import { z } from "zod";

export const dependencyStatusSchema = z.object({
  name: z.string().min(1),
  status: z.enum(["ok", "error"]),
  latency_ms: z.number().nonnegative(),
  detail: z.string().nullable().optional(),
});

export const healthReportSchema = z.object({
  status: z.enum(["ok", "degraded"]),
  service: z.string().min(1),
  version: z.string().min(1),
  environment: z.string().min(1),
  timestamp: z.string().datetime(),
  dependencies: z.array(dependencyStatusSchema),
});

export type HealthReport = z.infer<typeof healthReportSchema>;

export async function fetchHealthReport(): Promise<HealthReport> {
  const response = await fetch("/api/health", {
    cache: "no-store",
    headers: { Accept: "application/json" },
  });
  const payload: unknown = await response.json();
  const report = healthReportSchema.parse(payload);

  if (!response.ok && report.status !== "degraded") {
    throw new Error("The health endpoint returned an inconsistent response.");
  }
  return report;
}
