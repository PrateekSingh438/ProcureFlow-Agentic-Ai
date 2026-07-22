import { z } from "zod";

export const requestStatusSchema = z.enum([
  "draft",
  "collecting_quotes",
  "evaluating",
  "needs_clarification",
  "awaiting_approval",
  "approved",
  "rejected",
  "manual_review",
  "failed",
]);

export const workflowStageSchema = z.enum(["complete", "active", "waiting", "warning"]);

export const quoteStatusSchema = z.enum(["verified", "review_needed", "processing", "failed"]);

export const requirementSchema = z.object({
  id: z.string(),
  label: z.string(),
  value: z.string(),
  importance: z.enum(["required", "preferred"]),
});

export const quoteSchema = z.object({
  id: z.string(),
  vendorId: z.string().uuid().nullable().optional(),
  isRecommended: z.boolean(),
  vendor: z.string(),
  total: z.number(),
  score: z.number().min(0).max(100),
  deliveryDays: z.number().int().positive(),
  paymentTerms: z.string(),
  warranty: z.string(),
  status: quoteStatusSchema,
  strengths: z.array(z.string()),
  risks: z.array(z.string()),
  evidence: z.array(
    z.object({
      field: z.string(),
      value: z.string(),
      page: z.number().int().positive(),
      confidence: z.number().min(0).max(1),
      excerpt: z.string(),
    }),
  ),
});

export const recommendationSchema = z.object({
  outcome: z.enum(["recommend_vendor", "insufficient_evidence"]),
  vendorId: z.string().nullable(),
  vendor: z.string().nullable(),
  quotationId: z.string().nullable(),
  amount: z.number().nonnegative().nullable(),
  currency: z.string().length(3).nullable(),
  finalScore: z.number().min(0).max(100).nullable(),
  confidence: z.enum(["low", "medium", "high"]),
  reason: z.string(),
  approvalStatus: z.string().nullable(),
});

export const timelineEventSchema = z.object({
  id: z.string(),
  title: z.string(),
  description: z.string(),
  timestamp: z.string(),
  stage: workflowStageSchema,
  actor: z.string(),
});

export const clarificationSchema = z.object({
  id: z.string(),
  question: z.string(),
  context: z.string(),
  requestedAt: z.string(),
  status: z.enum(["open", "answered"]),
  answer: z.string().nullable().optional(),
});

export const auditEventSchema = z.object({
  id: z.string(),
  actor: z.string(),
  action: z.string(),
  object: z.string(),
  timestamp: z.string(),
  detail: z.string(),
  tone: z.enum(["neutral", "success", "warning"]),
});

export const procurementRequestSchema = z.object({
  id: z.string(),
  reference: z.string(),
  title: z.string(),
  category: z.string(),
  owner: z.string(),
  budget: z.number().positive(),
  currency: z.string().length(3),
  status: requestStatusSchema,
  progress: z.number().min(0).max(100),
  dueDate: z.string(),
  createdAt: z.string(),
  description: z.string(),
  requirements: z.array(requirementSchema),
  quotes: z.array(quoteSchema),
  recommendation: recommendationSchema.nullable(),
  timeline: z.array(timelineEventSchema),
  clarifications: z.array(clarificationSchema),
  audit: z.array(auditEventSchema),
});

export const workspaceSchema = z.object({
  user: z.object({
    name: z.string(),
    email: z.string().email(),
    role: z.string(),
    organization: z.string(),
  }),
  requests: z.array(procurementRequestSchema),
});

export type RequestStatus = z.infer<typeof requestStatusSchema>;
export type Requirement = z.infer<typeof requirementSchema>;
export type QuoteStatus = z.infer<typeof quoteStatusSchema>;
export type Quote = z.infer<typeof quoteSchema>;
export type Recommendation = z.infer<typeof recommendationSchema>;
export type TimelineEvent = z.infer<typeof timelineEventSchema>;
export type Clarification = z.infer<typeof clarificationSchema>;
export type AuditEvent = z.infer<typeof auditEventSchema>;
export type ProcurementRequest = z.infer<typeof procurementRequestSchema>;
export type Workspace = z.infer<typeof workspaceSchema>;

export const STATUS_LABELS: Record<RequestStatus, string> = {
  draft: "Draft",
  collecting_quotes: "Collecting quotes",
  evaluating: "Evaluating",
  needs_clarification: "Needs clarification",
  awaiting_approval: "Awaiting approval",
  approved: "Approved",
  rejected: "Rejected",
  manual_review: "Manual review",
  failed: "Failed",
};

export const QUOTE_STATUS_LABELS: Record<QuoteStatus, string> = {
  verified: "Verified",
  review_needed: "Review needed",
  processing: "Processing",
  failed: "Failed",
};

export const QUOTE_EXTRACTION_LABELS: Record<QuoteStatus, string> = {
  verified: "complete",
  review_needed: "complete; review needed",
  processing: "processing",
  failed: "failed",
};

export function formatMoney(value: number, currency = "USD") {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(value);
}

export function formatDate(value: string, options?: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat("en-US", options ?? { month: "short", day: "numeric", year: "numeric" }).format(
    new Date(value),
  );
}
