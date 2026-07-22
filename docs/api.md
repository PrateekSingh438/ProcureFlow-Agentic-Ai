# HTTP API guide

The FastAPI service is versioned under `/api/v1` except for root and health endpoints. Its generated
OpenAPI document is the canonical field-level contract:

- Interactive Swagger UI: `http://localhost:8000/docs`
- OpenAPI JSON: `http://localhost:8000/openapi.json`
- API root: `GET /`

All protected calls use `Authorization: Bearer <access_token>`. JSON bodies reject unknown fields.
UUIDs, timestamps, numbers, enums, and pagination limits are validated before a service runs.

## Cross-cutting behavior

- Access tokens expire after 15 minutes by default; refresh tokens after seven days. A refresh token
  is not accepted as an access token.
- Every handled response includes `X-Correlation-ID`. A valid incoming UUID is propagated;
  otherwise the server creates one. Include it when reporting an error.
- Protected resources derive tenant identity from the active database user. A resource in another
  organization is reported as `404`.
- Non-health routes have an in-process, per-client/per-path rate limit (default 300 requests per 60
  seconds). `429` includes `Retry-After`.
- Default request body cap is 20 MiB. Quotation ingestion also has a 25 MiB parser cap, so the
  effective normal HTTP limit is 20 MiB unless configuration changes both boundaries.
- Responses include API security headers: no sniffing, no framing, no referrer, restricted browser
  permissions, and an API-only `default-src 'none'` CSP.

Typical status codes are `201` created, `204` deleted, `401` missing/invalid/expired credentials,
`403` insufficient role, `404` tenant-scoped not found, `409` lifecycle/idempotency/duplicate
conflict, `413` size limit, `422` invalid input or document, `429` rate limited, and `503` dependency
unavailable.

## Endpoint catalog

### Service and authentication

| Method | Path | Authentication | Purpose |
|---|---|---|---|
| `GET` | `/` | None | Service name, version, docs and health links. |
| `GET` | `/health/live` | None | Process liveness; never probes dependencies. |
| `GET` | `/health/ready` | None | Database/cache/document-store readiness; returns `503` when degraded. |
| `POST` | `/api/v1/auth/register` | None | Create an organization and its initial admin; returns token pair. |
| `POST` | `/api/v1/auth/login` | None | Exchange email/password for token pair and safe user profile. |
| `POST` | `/api/v1/auth/refresh` | Refresh token body | Rotate into a fresh token pair. |
| `GET` | `/api/v1/auth/me` | Access token | Current active database-backed user. |

Registration accepts `organization_name`, `name`, normalized `email`, and an 8–128-character
password. Duplicate registration returns a generic `409`. Login deliberately uses the same
`401 Invalid email or password` response for unknown accounts and bad passwords.

### Procurement and requirements

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/procurement-requests` | Create an organization-owned draft. |
| `GET` | `/api/v1/procurement-requests?limit=50&offset=0` | Paginated tenant list. |
| `GET` | `/api/v1/procurement-requests/{request_id}` | Get one request. |
| `PATCH` | `/api/v1/procurement-requests/{request_id}` | Update creator-owned or privileged request. |
| `GET` | `/api/v1/procurement-requests/{request_id}/requirements` | List normalized requirements. |
| `POST` | `/api/v1/procurement-requests/{request_id}/requirements` | Add a strict requirement. |
| `POST` | `/api/v1/procurement-requests/{request_id}/requirements/extract` | Deterministically extract and validate request text. |
| `GET` | `/api/v1/procurement-requests/{request_id}/requirements/{requirement_id}` | Get a requirement. |
| `PATCH` | `/api/v1/procurement-requests/{request_id}/requirements/{requirement_id}` | Edit and revalidate a requirement. |
| `DELETE` | `/api/v1/procurement-requests/{request_id}/requirements/{requirement_id}` | Delete a requirement (`204`). |

Create request requires a nonblank title/description/category, positive integer quantity, positive
JSON-number budget, uppercase supported ISO 4217 currency, and optional future timezone-aware
deadlines. If both deadlines exist, evaluation cannot precede submission. Scoring weights are
stored on the request; the workflow requires the exact five dimensions to total 100 before scoring.

A requirement contains `name`, `description`, `type`, `data_type`, `operator`, `expected_value`,
optional canonical unit, `priority`, 0–100 weight, source text, and verification state. The schema
rejects incompatible combinations—for example, a list without `one_of`, a numeric comparison with
text, a boolean with a unit, or an unknown unit. Extraction accepts:

```json
{
  "text": "Need 50 laptops with at least 32 GB RAM and a three-year warranty.",
  "replace_existing": false
}
```

Its response includes extracted items, `valid`, `needs_clarification`, structured issues, and
extraction warnings. Contradictions are surfaced; the service does not silently pick one rule.

### Browser workspace adapter

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/workspace` | Project the authenticated tenant into the typed Next.js dashboard read model. |
| `POST` | `/api/v1/procurement-requests/{request_id}/approval` | Manager/director/admin browser convenience command that issues and consumes a protected approval challenge server-side. |

The workspace response contains safe user display data and request, requirement, quotation evidence,
evaluation, timeline, clarification, and audit projections. It never returns credentials, stored
approval-token hashes, or a raw approval challenge. The browser adapter calls the same
`ApprovalService` used by the normalized approval endpoints, so role, assignment, payload/request
hash, expiration, and one-use enforcement remain in force.

### Documents and quotation evidence

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/procurement-requests/{request_id}/quotations` | Multipart PDF upload, parse, normalize, and extract. |
| `GET` | `/api/v1/procurement-requests/{request_id}/quotations?limit=50&offset=0` | Paginated quotation list. |
| `GET` | `/api/v1/quotations/{quotation_id}` | Quotation plus extracted evidence fields. |
| `POST` | `/api/v1/quotations/{quotation_id}/extract` | Re-run extraction from retained page text. |
| `GET` | `/api/v1/procurement-requests/{request_id}/documents?limit=50&offset=0` | List source document metadata/page text. |
| `GET` | `/api/v1/documents/{document_id}` | Get one document without exposing a storage path. |

Upload uses `multipart/form-data` with required `file` and optional `vendor_id`. The response groups
`document`, `quotation`, and `extraction`. Each extracted field returns normalized and raw value,
unit, source document/page/excerpt, confidence, extraction method, and verification state. Arithmetic
verification returns stated/expected total, difference, explanation, and nullable validity.

Document-specific errors use a structured `detail` with codes including `invalid_pdf`,
`corrupt_pdf`, `password_protected_pdf`, `empty_pdf`, `pdf_too_large`, `parser_unavailable`, and
`duplicate_document`. A duplicate also returns the existing document ID.

### Workflow, clarification, approval, and audit

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/procurement-requests/{request_id}/workflows` | Idempotently start and advance a bounded workflow. |
| `GET` | `/api/v1/procurement-requests/{request_id}/workflows` | List request runs. |
| `GET` | `/api/v1/workflows/{workflow_id}` | Read persisted state/status. |
| `POST` | `/api/v1/workflows/{workflow_id}/resume?concurrency_limit=4` | Resume a verified non-terminal run. |
| `POST` | `/api/v1/workflows/{workflow_id}/cancel` | Initiator or manager/director/admin cancellation. |
| `GET` | `/api/v1/workflows/{workflow_id}/audit` | Hash-chain events plus integrity result. |
| `GET` | `/api/v1/workflows/{workflow_id}/events?follow=false` | Server-Sent Event stream; follow up to 300 seconds. |
| `POST` | `/api/v1/clarifications/{clarification_id}/decision` | Manager/director/admin approves or rejects mock send. |
| `GET` | `/api/v1/vendors/{vendor_id}/mock-inbox` | Read approved mock messages. |
| `POST` | `/api/v1/clarifications/{clarification_id}/responses` | Attach mock vendor reply and resume when ready. |

The mock inbox and reply endpoints are local-test simulators, not authenticated vendor channels.
They require `ENABLE_DEMO_VENDOR_CHANNEL=true` plus a manager/director/admin actor; configuration
validation rejects that flag in staging and production. A hosted deployment therefore cannot turn
an ordinary user reply into vendor evidence. Production clarification remains pending until a
future connector verifies an external vendor identity, message integrity, and tenant/vendor binding.
| `POST` | `/api/v1/workflows/{workflow_id}/approvals` | Bind current recommendation to a one-use approval token. |
| `GET` | `/api/v1/approvals/pending` | List tenant pending approvals. |
| `GET` | `/api/v1/approvals/{approval_id}` | Get approval metadata; never returns token hash. |
| `POST` | `/api/v1/approvals/{approval_id}/decision` | Manager/director/admin approve, reject, or edit. |
| `GET` | `/api/v1/purchase-orders` | List internal, unexecuted PO drafts. |

Workflow start accepts a unique idempotency key, the complete 1–25 tenant-owned eligible quotation
ID set, unique bound vendor IDs, `max_iterations` 1–20, and concurrency 1–10. It rejects unknown
fields: scores, financial values, requirements, and evidence cannot be supplied by the caller. The
service rebuilds those facts from persisted tenant rows, chooses the newest quotation per vendor,
and rejects cherry-picked/stale identifier sets. Read [Workflow](workflow.md) for the full state and
routing contract.

Creating an approval returns its plaintext `approval_token` exactly once. The client must protect
it and send it in the decision body. The submitted action must match the server's exact persisted
vendor, quotation, amount, currency, and final score. Rejection requires a reason; edit may select
another currently eligible vendor but cannot override its financial fields, and returns a
replacement approval/token. Approval may return `purchase_order_id`, but this is a draft with
`executed=false`.

## PowerShell quick path

Start with the no-Docker setup from the README. Then:

```powershell
$api = "http://localhost:8000"
$login = Invoke-RestMethod -Method Post -Uri "$api/api/v1/auth/login" `
  -ContentType "application/json" `
  -Body '{"email":"demo@procureflow.local","password":"ProcureFlowDemo!2026"}'
$headers = @{ Authorization = "Bearer $($login.access_token)" }

Invoke-RestMethod -Uri "$api/api/v1/auth/me" -Headers $headers
Invoke-RestMethod -Uri "$api/api/v1/procurement-requests" -Headers $headers
Invoke-RestMethod -Uri "$api/health/ready"
```

Create a request with future deadlines computed by PowerShell:

```powershell
$submission = (Get-Date).ToUniversalTime().AddDays(14).ToString("o")
$evaluation = (Get-Date).ToUniversalTime().AddDays(21).ToString("o")
$body = @{
  title = "Developer laptop refresh"
  description = "Purchase 20 laptops with 32 GB RAM and three-year support."
  category = "IT hardware"
  quantity = 20
  budget_amount = 60000
  budget_currency = "USD"
  submission_deadline = $submission
  evaluation_deadline = $evaluation
  scoring_weights = @{
    technical = 30; commercial = 30; delivery = 15; risk = 10; compliance = 15
  }
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri "$api/api/v1/procurement-requests" `
  -Headers $headers -ContentType "application/json" -Body $body
```

## Troubleshooting

| Result | Check |
|---|---|
| API fails at import/start | `.env` exists and `DATABASE_URL`, `REDIS_URL`, and `JWT_SECRET_KEY` parse correctly. Production requires a unique random secret of at least 48 characters. |
| Readiness `503` locally | Run migrations, confirm `data/procureflow.db` is writable, and use `REDIS_URL=memory://`. |
| `401` immediately | Send the access token, not refresh token; verify issuer/audience/secret and active user. |
| `403` on decision | The database role must be manager, director, or admin; a JWT role claim alone never grants access. |
| Cross-tenant object is `404` | Expected non-disclosure behavior; verify the authenticated organization. |
| Upload `413` | Keep the complete multipart request below the configured body cap. |
| PDF reports `needs_ocr` | Install host Tesseract and the `apps/api[ocr]` extra, then re-extract. |
| Duplicate PDF `409` | Use `existing_document_id`; do not upload identical tenant content again. |
| Workflow/approval `409` | Inspect lifecycle state, pending clarifications, idempotency key, token expiration, and whether the request changed. |
| Browser CORS failure | Add the exact HTTPS frontend origin to `CORS_ORIGINS`; production rejects wildcards, HTTP, credentials, paths, queries, and fragments. |

Do not log tokens, passwords, source documents, or approval plaintext tokens. Use correlation IDs
and safe entity IDs for diagnostics.
