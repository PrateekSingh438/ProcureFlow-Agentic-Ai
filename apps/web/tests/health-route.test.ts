import { afterEach, describe, expect, it, vi } from "vitest";

import { GET } from "@/app/api/health/route";

const healthyReport = {
  status: "ok",
  service: "ProcureFlow API",
  version: "0.1.0",
  environment: "test",
  timestamp: "2026-07-21T12:00:00Z",
  dependencies: [
    { name: "postgresql", status: "ok", latency_ms: 1.2 },
    { name: "redis", status: "ok", latency_ms: 0.4 },
  ],
} as const;

const originalInternalUrl = process.env.API_INTERNAL_URL;
const originalPublicUrl = process.env.NEXT_PUBLIC_API_URL;

function restoreEnvironment() {
  if (originalInternalUrl === undefined) {
    delete process.env.API_INTERNAL_URL;
  } else {
    process.env.API_INTERNAL_URL = originalInternalUrl;
  }
  if (originalPublicUrl === undefined) {
    delete process.env.NEXT_PUBLIC_API_URL;
  } else {
    process.env.NEXT_PUBLIC_API_URL = originalPublicUrl;
  }
}

afterEach(() => {
  restoreEnvironment();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("GET /api/health", () => {
  it("fails safely when no API URL is configured", async () => {
    delete process.env.API_INTERNAL_URL;
    delete process.env.NEXT_PUBLIC_API_URL;

    const response = await GET();
    const payload = await response.json();

    expect(response.status).toBe(503);
    expect(payload.dependencies[0].detail).toBe("API URL is not configured");
  });

  it("fails safely when the API URL is invalid", async () => {
    process.env.API_INTERNAL_URL = "not a URL";

    const response = await GET();
    const payload = await response.json();

    expect(response.status).toBe(503);
    expect(payload.dependencies[0].detail).toBe("API URL is invalid");
  });

  it("proxies a healthy typed response", async () => {
    process.env.API_INTERNAL_URL = "http://api:8000";
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: vi.fn().mockResolvedValue(healthyReport),
    });
    vi.stubGlobal("fetch", fetchMock);

    const response = await GET();

    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toEqual(healthyReport);
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://api:8000/health/ready");
  });

  it("preserves a base path and upstream degraded details", async () => {
    process.env.API_INTERNAL_URL = "https://example.test/platform";
    const degradedReport = {
      ...healthyReport,
      status: "degraded",
      dependencies: [
        { name: "postgresql", status: "error", latency_ms: 3.1, detail: "PostgreSQL is unavailable" },
      ],
    } as const;
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      json: vi.fn().mockResolvedValue(degradedReport),
    });
    vi.stubGlobal("fetch", fetchMock);

    const response = await GET();
    const payload = await response.json();

    expect(response.status).toBe(503);
    expect(payload.dependencies[0].detail).toBe("PostgreSQL is unavailable");
    expect(String(fetchMock.mock.calls[0][0])).toBe("https://example.test/platform/health/ready");
  });

  it("rejects a malformed upstream response", async () => {
    process.env.API_INTERNAL_URL = "http://api:8000";
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: vi.fn().mockResolvedValue({ status: "ok" }),
      }),
    );

    const response = await GET();
    const payload = await response.json();

    expect(response.status).toBe(503);
    expect(payload.dependencies[0].detail).toBe("API returned an invalid health response");
  });
});
