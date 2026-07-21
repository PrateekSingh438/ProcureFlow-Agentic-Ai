import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ServiceReadiness } from "@/components/service-readiness";
import { fetchHealthReport, healthReportSchema } from "@/lib/health";

const healthyReport = {
  status: "ok",
  service: "procureflow-api",
  version: "0.1.0",
  environment: "test",
  timestamp: "2026-07-21T12:00:00Z",
  dependencies: [
    { name: "postgresql", status: "ok", latency_ms: 2.4 },
    { name: "redis", status: "ok", latency_ms: 0.8 },
  ],
} as const;

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("health schema", () => {
  it("rejects malformed dependency responses", () => {
    expect(() => healthReportSchema.parse({ ...healthyReport, dependencies: [{ name: "redis" }] })).toThrow();
  });
});

describe("fetchHealthReport", () => {
  it("preserves actionable details from a degraded response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        json: vi.fn().mockResolvedValue({
          ...healthyReport,
          status: "degraded",
          dependencies: [
            { name: "postgresql", status: "error", latency_ms: 2.4, detail: "PostgreSQL is unavailable" },
          ],
        }),
      }),
    );

    await expect(fetchHealthReport()).resolves.toMatchObject({
      status: "degraded",
      dependencies: [{ status: "error", detail: "PostgreSQL is unavailable" }],
    });
  });
});

describe("ServiceReadiness", () => {
  it("renders live dependency state and refreshes on demand", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: vi.fn().mockResolvedValue(healthyReport),
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<ServiceReadiness />, { wrapper });

    expect(await screen.findByText("All systems ready")).toBeInTheDocument();
    expect(screen.getByText("postgresql")).toBeInTheDocument();
    expect(screen.getByText("redis")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Refresh platform health" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });

  it("shows a recoverable unavailable state", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));

    render(<ServiceReadiness />, { wrapper });

    expect(await screen.findByText("Readiness check unavailable")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh platform health" })).toBeEnabled();
  });

  it("shows the failing dependency in a degraded report", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        json: vi.fn().mockResolvedValue({
          ...healthyReport,
          status: "degraded",
          dependencies: [{ name: "redis", status: "error", latency_ms: 4.2, detail: "Redis is unavailable" }],
        }),
      }),
    );

    render(<ServiceReadiness />, { wrapper });

    expect(await screen.findByText("Services need attention")).toBeInTheDocument();
    expect(screen.getByText("redis")).toBeInTheDocument();
    expect(screen.getByText("error")).toBeInTheDocument();
    expect(screen.getByText("Redis is unavailable")).toBeInTheDocument();
  });
});
