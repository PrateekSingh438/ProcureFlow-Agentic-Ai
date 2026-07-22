import { demoWorkspace } from "@/lib/demo-data";
import {
  type ProcurementRequest,
  procurementRequestSchema,
  type Workspace,
  workspaceSchema,
} from "@/lib/procurement";
import { z, type ZodType } from "zod";

export const ACCESS_TOKEN_STORAGE_KEY = "procureflow.access_token";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code = "api_error",
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export class SessionExpiredError extends ApiError {
  constructor() {
    super("Your session has expired. Sign in again to continue.", 401, "session_expired");
    this.name = "SessionExpiredError";
  }
}

export type ApiClientOptions = {
  baseUrl?: string;
  getAccessToken?: () => string | null;
  demo?: boolean;
  fetcher?: typeof fetch;
};

const tokenResponseSchema = z.object({
  access_token: z.string().min(1),
  refresh_token: z.string().min(1),
  token_type: z.literal("bearer"),
  expires_in: z.number().int().positive(),
  user: z.object({
    id: z.string(),
    name: z.string(),
    email: z.string().email(),
    role: z.string(),
    organization_id: z.string(),
    is_active: z.boolean(),
    created_at: z.string(),
    updated_at: z.string(),
  }),
});

const backendRequestSchema = z.object({ id: z.string() }).passthrough();
const extractionResponseSchema = z
  .object({ items: z.array(z.object({ id: z.string() }).passthrough()) })
  .passthrough();
const requirementResponseSchema = z.object({ id: z.string() }).passthrough();
const quotationUploadResponseSchema = z
  .object({
    quotation: z.object({ id: z.string(), vendor_id: z.string().nullable() }).passthrough(),
    extraction: z.object({ status: z.string() }).passthrough(),
  })
  .passthrough();
const workflowResponseSchema = z
  .object({
    id: z.string().uuid(),
    status: z.enum([
      "running",
      "awaiting_documents",
      "clarification_required",
      "awaiting_approval",
      "approved",
      "rejected",
      "completed",
      "failed",
      "cancelled",
    ]),
  })
  .passthrough();
const decisionResponseSchema = z.object({
  requestId: z.string(),
  decision: z.enum(["approved", "rejected"]),
  note: z.string(),
  recordedAt: z.string(),
});

export type LoginResult = z.infer<typeof tokenResponseSchema>;

function inferQuantity(payload: Pick<ProcurementRequest, "description" | "requirements">) {
  const quantityRequirement = payload.requirements.find((item) => /quantity|units?|seats?/i.test(item.label));
  const candidate = quantityRequirement?.value ?? payload.description;
  const parsed = Number(candidate.match(/\b(\d{1,9})\b/)?.[1]);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : 1;
}

function inferCategory(title: string) {
  if (/laptop|computer|server|hardware|headset|monitor/i.test(title)) return "IT hardware";
  if (/software|license|subscription|cloud|saas/i.test(title)) return "Software";
  if (/consult|service|support/i.test(title)) return "Professional services";
  return "General procurement";
}

function requirementPayload(requirement: ProcurementRequest["requirements"][number]) {
  const type = /deliver|lead time|shipping/i.test(requirement.label)
    ? "delivery"
    : /support|warranty|service level/i.test(requirement.label)
      ? "support"
      : /compliance|certif|sustain|security/i.test(requirement.label)
        ? "compliance"
        : /price|budget|payment|cost/i.test(requirement.label)
          ? "commercial"
          : "technical";
  return {
    name: requirement.label,
    description: `${requirement.label}: ${requirement.value}`,
    type,
    data_type: "string",
    operator: "contains",
    expected_value: requirement.value,
    unit: null,
    priority: requirement.importance === "required" ? "mandatory" : "preferred",
    weight: requirement.importance === "required" ? 1 : 0.5,
    source_text: `${requirement.label}: ${requirement.value}`,
  };
}

function validationMessage(detail: unknown, status: number) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item && typeof item === "object" && "msg" in item ? String(item.msg) : ""))
      .filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  return `Request failed with status ${status}.`;
}

function workflowIdempotencyKey(requestId: string, quotationIds: string[]) {
  const material = [requestId, ...quotationIds].join("|");
  let hash = 2166136261;
  for (let index = 0; index < material.length; index += 1) {
    hash = Math.imul(hash ^ material.charCodeAt(index), 16777619) >>> 0;
  }
  return `workspace:${requestId}:${quotationIds.length}:${hash.toString(16).padStart(8, "0")}`;
}

export class ProcurementApiClient {
  private readonly baseUrl: string;
  private readonly fetcher: typeof fetch;

  constructor(private readonly options: ApiClientOptions = {}) {
    this.baseUrl = options.baseUrl ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
    this.fetcher = options.fetcher ?? fetch;
  }

  get isDemo() {
    return this.options.demo ?? false;
  }

  async login(email: string, password: string): Promise<LoginResult> {
    return this.request(
      "/api/v1/auth/login",
      tokenResponseSchema,
      {
        method: "POST",
        body: JSON.stringify({ email, password }),
      },
      false,
    );
  }

  async workspace(): Promise<Workspace> {
    if (this.isDemo) return structuredClone(demoWorkspace);
    return this.request("/api/v1/workspace", workspaceSchema);
  }

  async createRequest(
    payload: Pick<
      ProcurementRequest,
      "title" | "description" | "budget" | "currency" | "dueDate" | "requirements"
    >,
  ) {
    if (this.isDemo) {
      const created = {
        ...demoWorkspace.requests[0],
        ...payload,
        id: `demo-${Date.now()}`,
        reference: `PF-${1050 + demoWorkspace.requests.length}`,
        status: "draft" as const,
        progress: 12,
        quotes: [],
        recommendation: null,
        timeline: [],
        clarifications: [],
        audit: [],
        createdAt: new Date().toISOString(),
      };
      return procurementRequestSchema.parse(created);
    }

    const created = await this.request(
      "/api/v1/procurement-requests",
      backendRequestSchema,
      {
        method: "POST",
        body: JSON.stringify({
          title: payload.title,
          description: payload.description,
          category: inferCategory(payload.title),
          quantity: inferQuantity(payload),
          budget_amount: payload.budget,
          budget_currency: payload.currency,
          submission_deadline: payload.dueDate,
          scoring_weights: {},
        }),
      },
    );
    const extractionText = [
      payload.description,
      "Confirmed requirements:",
      ...payload.requirements.map(
        (item) => `- ${item.label}: ${item.value} (${item.importance})`,
      ),
    ].join("\n");
    const extracted = await this.request(
      `/api/v1/procurement-requests/${created.id}/requirements/extract`,
      extractionResponseSchema,
      {
        method: "POST",
        body: JSON.stringify({ text: extractionText, replace_existing: true }),
      },
    );
    for (const [index, requirement] of payload.requirements.entries()) {
      const existing = extracted.items[index];
      await this.request(
        existing
          ? `/api/v1/procurement-requests/${created.id}/requirements/${existing.id}`
          : `/api/v1/procurement-requests/${created.id}/requirements`,
        requirementResponseSchema,
        {
          method: existing ? "PATCH" : "POST",
          body: JSON.stringify(requirementPayload(requirement)),
        },
      );
    }
    for (const extra of extracted.items.slice(payload.requirements.length)) {
      await this.requestWithoutBody(
        `/api/v1/procurement-requests/${created.id}/requirements/${extra.id}`,
        { method: "DELETE" },
      );
    }
    const workspace = await this.workspace();
    const projected = workspace.requests.find((item) => item.id === created.id);
    if (!projected) throw new ApiError("The created request was not returned by the workspace.", 502, "contract_error");
    return projected;
  }

  async decide(requestId: string, decision: "approved" | "rejected", note: string) {
    if (this.isDemo) return { requestId, decision, note, recordedAt: new Date().toISOString() };
    return this.request(`/api/v1/procurement-requests/${requestId}/approval`, decisionResponseSchema, {
      method: "POST",
      body: JSON.stringify({ decision, note }),
    });
  }

  async uploadQuotation(requestId: string, file: File, vendorId?: string) {
    if (this.isDemo) {
      return { quotation: { id: `demo-quote-${Date.now()}`, vendor_id: vendorId ?? null }, extraction: { status: "completed" } };
    }
    const body = new FormData();
    body.append("file", file, file.name);
    if (vendorId) body.append("vendor_id", vendorId);
    return this.request(
      `/api/v1/procurement-requests/${requestId}/quotations`,
      quotationUploadResponseSchema,
      { method: "POST", body },
    );
  }

  async startEvaluation(request: ProcurementRequest) {
    if (this.isDemo) {
      return { id: `demo-workflow-${Date.now()}`, status: "awaiting_approval" as const };
    }
    const eligibleQuotes = request.quotes.filter(
      (quote) => quote.status !== "processing" && quote.status !== "failed",
    );
    const unbound = eligibleQuotes.find((quote) => !quote.vendorId);
    if (unbound) {
      throw new ApiError(
        `Quotation ${unbound.id} must be bound to an active vendor before evaluation.`,
        422,
        "vendor_required",
      );
    }
    const quotationIds = [...new Set(eligibleQuotes.map((quote) => quote.id))].sort();
    const vendorIds = [
      ...new Set(eligibleQuotes.map((quote) => quote.vendorId).filter((id): id is string => Boolean(id))),
    ].sort();
    if (!quotationIds.length || !vendorIds.length) {
      throw new ApiError(
        "Upload at least one completed quotation with a recognized vendor before evaluation.",
        422,
        "vendor_required",
      );
    }
    return this.request(
      `/api/v1/procurement-requests/${request.id}/workflows`,
      workflowResponseSchema,
      {
        method: "POST",
        body: JSON.stringify({
          idempotency_key: workflowIdempotencyKey(request.id, quotationIds),
          quotation_ids: quotationIds,
          vendor_ids: vendorIds,
          max_iterations: 8,
          concurrency_limit: Math.min(4, vendorIds.length),
        }),
      },
    );
  }

  async workflow(workflowId: string) {
    return this.request(`/api/v1/workflows/${workflowId}`, workflowResponseSchema);
  }

  private async request<T>(
    path: string,
    schema: ZodType<T>,
    init?: RequestInit,
    unauthorizedMeansExpired = true,
  ): Promise<T> {
    const token = this.options.getAccessToken?.();
    const isMultipart = typeof FormData !== "undefined" && init?.body instanceof FormData;
    const response = await this.fetcher(`${this.baseUrl}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(isMultipart ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...init?.headers,
      },
    });

    if (response.status === 401 && unauthorizedMeansExpired) throw new SessionExpiredError();
    if (!response.ok) {
      const body = (await response.json().catch(() => null)) as
        | { detail?: unknown; code?: string }
        | null;
      throw new ApiError(
        validationMessage(body?.detail, response.status),
        response.status,
        body?.code,
      );
    }

    return schema.parse(await response.json());
  }

  private async requestWithoutBody(path: string, init: RequestInit): Promise<void> {
    const token = this.options.getAccessToken?.();
    const response = await this.fetcher(`${this.baseUrl}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...init.headers,
      },
    });
    if (response.status === 401) throw new SessionExpiredError();
    if (!response.ok) {
      const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
      throw new ApiError(validationMessage(body?.detail, response.status), response.status);
    }
  }
}
