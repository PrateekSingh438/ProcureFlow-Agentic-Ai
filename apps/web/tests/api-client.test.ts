import { describe, expect, it, vi } from "vitest";

import { ProcurementApiClient, SessionExpiredError } from "@/lib/api-client";
import { demoWorkspace } from "@/lib/demo-data";

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ProcurementApiClient", () => {
  it("returns a schema-validated seeded workspace in demo mode", async () => {
    const client = new ProcurementApiClient({ demo: true });
    const workspace = await client.workspace();

    expect(workspace.user.organization).toBe("Northstar Systems");
    expect(workspace.requests[0].quotes[0]).toMatchObject({ vendor: "Aperture Technologies", score: 92 });
  });

  it("sends a bearer token and validates live API data", async () => {
    const fetcher = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({
        user: { name: "A", email: "a@example.com", role: "Manager", organization: "Test" },
        requests: [],
      }),
    });
    const client = new ProcurementApiClient({ demo: false, baseUrl: "https://api.example.test", getAccessToken: () => "secret-token", fetcher });

    await expect(client.workspace()).resolves.toMatchObject({ requests: [] });
    expect(fetcher).toHaveBeenCalledWith(
      "https://api.example.test/api/v1/workspace",
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: "Bearer secret-token" }) }),
    );
  });

  it("turns an unauthorized response into a session-expired boundary", async () => {
    const fetcher = vi.fn().mockResolvedValue({ ok: false, status: 401, json: vi.fn() });
    const client = new ProcurementApiClient({ demo: false, fetcher });

    await expect(client.workspace()).rejects.toBeInstanceOf(SessionExpiredError);
  });

  it("logs in explicitly without treating invalid credentials as an expired session", async () => {
    const fetcher = vi.fn().mockResolvedValue(response({
      access_token: "access-token",
      refresh_token: "refresh-token",
      token_type: "bearer",
      expires_in: 900,
      user: {
        id: "00000000-0000-0000-0000-000000000001",
        name: "Maya",
        email: "maya@example.com",
        role: "manager",
        organization_id: "00000000-0000-0000-0000-000000000002",
        is_active: true,
        created_at: "2026-07-21T00:00:00Z",
        updated_at: "2026-07-21T00:00:00Z",
      },
    }));
    const client = new ProcurementApiClient({ demo: false, fetcher });

    await expect(client.login("maya@example.com", "secret password")).resolves.toMatchObject({ access_token: "access-token" });
    expect(JSON.parse(fetcher.mock.calls[0][1].body as string)).toEqual({ email: "maya@example.com", password: "secret password" });
  });

  it("maps a UI request, persists edited extracted requirements, and returns its projection", async () => {
    const projected = { ...structuredClone(demoWorkspace.requests[0]), id: "00000000-0000-0000-0000-000000000101", requirements: [{ id: "r1", label: "Memory", value: "64 GB", importance: "required" as const }] };
    const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/procurement-requests") && init?.method === "POST") return response({ id: projected.id });
      if (url.endsWith("/requirements/extract")) return response({ items: [{ id: "00000000-0000-0000-0000-000000000201" }] });
      if (url.includes("/requirements/00000000-0000-0000-0000-000000000201")) return response({ id: "00000000-0000-0000-0000-000000000201" });
      if (url.endsWith("/workspace")) return response({ user: demoWorkspace.user, requests: [projected] });
      return response({ detail: "unexpected" }, 500);
    });
    const client = new ProcurementApiClient({ demo: false, getAccessToken: () => "token", fetcher });

    const created = await client.createRequest({
      title: "Engineering laptops",
      description: "Purchase 42 laptops",
      budget: 128000,
      currency: "USD",
      dueDate: "2026-08-12T17:00:00Z",
      requirements: [{ id: "ui-r1", label: "Memory", value: "64 GB", importance: "required" }],
    });

    expect(created.id).toBe(projected.id);
    const createBody = JSON.parse(fetcher.mock.calls[0][1]?.body as string);
    expect(createBody).toMatchObject({ quantity: 42, budget_amount: 128000, budget_currency: "USD" });
    const patchCall = fetcher.mock.calls.find(([url]) => String(url).includes("/requirements/00000000"));
    expect(JSON.parse(patchCall?.[1]?.body as string)).toMatchObject({ name: "Memory", expected_value: "64 GB", priority: "mandatory" });
  });

  it("uploads multipart and starts from complete quote identifiers without inventing evaluation facts", async () => {
    const fetcher = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      void _init;
      const url = String(input);
      if (url.endsWith("/quotations")) return response({ quotation: { id: "q1", vendor_id: "00000000-0000-0000-0000-000000000301" }, extraction: { status: "completed" } }, 201);
      return response({ id: "00000000-0000-0000-0000-000000000401", status: "awaiting_approval" }, 201);
    });
    const client = new ProcurementApiClient({ demo: false, getAccessToken: () => "token", fetcher });
    await client.uploadQuotation("00000000-0000-0000-0000-000000000101", new File(["%PDF-1.7"], "Aperture_quote.pdf", { type: "application/pdf" }));

    const uploadInit = fetcher.mock.calls[0][1] as RequestInit;
    expect(uploadInit.body).toBeInstanceOf(FormData);
    expect(uploadInit.headers).not.toHaveProperty("Content-Type");

    const request = structuredClone(demoWorkspace.requests[0]);
    request.id = "00000000-0000-0000-0000-000000000101";
    request.quotes.forEach((quote, index) => {
      quote.id = `00000000-0000-0000-0000-00000000031${index + 1}`;
    });
    request.quotes.push({
      ...structuredClone(request.quotes[0]),
      id: "00000000-0000-0000-0000-000000000314",
      isRecommended: false,
    });
    request.quotes.push({
      ...structuredClone(request.quotes[1]),
      id: "00000000-0000-0000-0000-000000000315",
      status: "processing",
    });
    request.quotes.push({
      ...structuredClone(request.quotes[1]),
      id: "00000000-0000-0000-0000-000000000316",
      status: "failed",
    });
    await client.startEvaluation(request);
    const workflowBody = JSON.parse(fetcher.mock.calls[1][1]?.body as string);
    expect(workflowBody.idempotency_key.length).toBeLessThanOrEqual(255);
    expect(Object.keys(workflowBody).sort()).toEqual([
      "concurrency_limit",
      "idempotency_key",
      "max_iterations",
      "quotation_ids",
      "vendor_ids",
    ]);
    expect(workflowBody.quotation_ids).toEqual([
      "00000000-0000-0000-0000-000000000311",
      "00000000-0000-0000-0000-000000000312",
      "00000000-0000-0000-0000-000000000313",
      "00000000-0000-0000-0000-000000000314",
    ]);
    expect(workflowBody.vendor_ids).toEqual([
      "00000000-0000-0000-0000-000000000301",
      "00000000-0000-0000-0000-000000000302",
      "00000000-0000-0000-0000-000000000303",
    ]);
    expect(workflowBody.concurrency_limit).toBe(3);
    expect(JSON.stringify(workflowBody)).not.toMatch(/technical_score|commercial_score|evidence|request_text/);
  });

});
