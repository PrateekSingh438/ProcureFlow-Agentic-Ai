import { NextResponse } from "next/server";

import { healthReportSchema } from "@/lib/health";

export const dynamic = "force-dynamic";

function unavailableResponse(detail: string) {
  return NextResponse.json(
    {
      status: "degraded",
      service: "procureflow-web",
      version: "0.1.0",
      environment: process.env.NODE_ENV ?? "development",
      timestamp: new Date().toISOString(),
      dependencies: [
        {
          name: "api",
          status: "error",
          latency_ms: 0,
          detail,
        },
      ],
    },
    { status: 503 },
  );
}

export async function GET() {
  const apiBaseUrl = process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL;
  if (!apiBaseUrl) {
    return unavailableResponse("API URL is not configured");
  }

  let endpoint: URL;
  try {
    const base = new URL(apiBaseUrl);
    base.hash = "";
    base.search = "";
    if (!base.pathname.endsWith("/")) {
      base.pathname = `${base.pathname}/`;
    }
    endpoint = new URL("health/ready", base);
  } catch {
    return unavailableResponse("API URL is invalid");
  }

  try {
    const response = await fetch(endpoint, {
      cache: "no-store",
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(4_000),
    });
    const payload: unknown = await response.json();
    const parsed = healthReportSchema.safeParse(payload);

    if (!parsed.success) {
      return unavailableResponse("API returned an invalid health response");
    }
    return NextResponse.json(parsed.data, {
      status: response.ok && parsed.data.status === "ok" ? 200 : 503,
    });
  } catch {
    return unavailableResponse("API is unreachable");
  }
}
