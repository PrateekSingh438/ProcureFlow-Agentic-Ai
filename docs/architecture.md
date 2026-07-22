# ProcureFlow architecture

ProcureFlow is an evidence-first procurement evaluation system. It accepts a structured request
and untrusted quotation PDFs, preserves page-level evidence, evaluates vendors with deterministic
rules, pauses for missing or contradictory information, and requires a human decision before it
creates a purchase-order draft. The local profile runs without Docker, cloud accounts, or an AI
provider key.

## System context

```mermaid
flowchart LR
    User[Requester / evaluator / approver]
    Browser[Browser]
    Web[Next.js 15 web app]
    API[FastAPI service]
    Auth[JWT + Argon2id]
    Domain[Procurement, document, workflow, approval services]
    SQL[(SQLite local\nPostgreSQL production)]
    Files[(Local content-addressed files\nS3-compatible storage)]
    Cache[(In-process local cache\nRedis production)]
    MCP[Five FastMCP services]
    Inbox[Approval-gated mock vendor inbox]
    Eval[Deterministic benchmark runner]

    User --> Browser --> Web
    Web -->|JSON / multipart / bearer-authenticated polling| API
    API --> Auth
    API --> Domain
    Domain --> SQL
    Domain --> Files
    API --> Cache
    Domain -. typed tool boundary .-> MCP
    MCP --> Inbox
    Eval -->|regression metrics| Domain
```

The Next.js application provides the dashboard, request, comparison, evidence, clarification,
approval, and audit experiences. Its sign-in path stores a short-lived access token in browser
session storage and loads a tenant-scoped `/api/v1/workspace` projection. The live client maps
request creation and requirement reconciliation, multipart quotation upload, bounded workflow
start/status polling, clarification decisions, and approval decisions to FastAPI. Live vendor
responses require a future authenticated connector; the browser never impersonates a vendor.
Reviewers can instead choose the explicit seeded-demo button for a reproducible product tour without
a backend session. FastAPI remains the authoritative domain API and publishes OpenAPI at `/docs`;
see [API guide](api.md).

## Runtime profiles

| Concern | No-Docker local profile | Production-oriented profile |
|---|---|---|
| Web | `next dev` on port 3000 | Vercel or a Node runtime |
| API | Uvicorn on port 8000 | Managed Python runtime |
| Database | SQLite through `aiosqlite` | PostgreSQL through `asyncpg` |
| Cache/readiness | `memory://` | Managed Redis/Valkey URL |
| Documents | Atomic local files under `data/documents` | S3-compatible private object storage |
| MCP | Five local stdio processes | Excluded from the secure baseline until OAuth and persistent adapters replace demo auth/state |
| AI/OCR | Deterministic extraction; OCR optional | Same baseline; optional Tesseract and provider adapters |

`scripts/setup-local.ps1` creates the virtual environment, installs Python and Node dependencies,
copies `.env.example`, creates the local data directory, and applies Alembic migrations.
`scripts/dev.ps1` starts the web and API processes together. No Docker daemon is used.

The free-tier Render blueprint intentionally provisions only one FastAPI web service. PostgreSQL,
Redis, and private object-storage URLs are supplied from Neon Free, Upstash Free, and Supabase
Storage Free; the Blueprint creates no paid disk, datastore, worker, or fixed demo identity. The
frontend is configured separately for Vercel Hobby. Demo-authenticated, in-memory MCP processes are
not deployed until transport OAuth and persistent transactional adapters are available.

## Backend layers

```text
apps/api/app/api          HTTP contracts and dependency wiring
apps/api/app/schemas      Strict Pydantic request/response types
apps/api/app/security     Tokens, passwords, tenant identity, content defenses
apps/api/app/services     Business transactions and orchestration
apps/api/app/workflow     Typed state, scoring, conflict and parallel evaluation functions
apps/api/app/models       SQLAlchemy persistence models
apps/api/app/storage      Local and S3-compatible document adapters
apps/api/alembic          Reproducible schema migrations
```

Routes never take an organization identifier as authority. Authentication loads the active user
from the database, and services derive `organization_id` from that user. Queries include the tenant
predicate and intentionally return `404` for a cross-tenant resource so existence is not disclosed.

## Evidence path

1. The upload boundary validates size, MIME type, `.pdf` extension, and a `%PDF-` magic header.
2. PyMuPDF rejects corrupt, empty, and password-protected files and preserves one-based page text.
   Image-only pages may use the optional Tesseract adapter; unavailable OCR becomes an explicit
   state rather than invented text.
3. The SHA-256 digest is both a tenant-level duplicate key and part of a server-generated,
   traversal-safe storage key.
4. Quotation extraction stores normalized and raw values, unit, page, excerpt, method, confidence,
   and verification state. Missing values remain `null`/missing; low-confidence and inconsistent
   totals remain reviewable.
5. Ranking consumes normalized evaluation facts. It does not overwrite or detach the evidence.

Uploaded text is always untrusted data. The content scanner flags instruction overrides, tool
requests, secret-exfiltration text, and attempted external actions. Any future LLM adapter must use
the provided untrusted-document delimiter and must not grant document text tool authority.

## Durable workflow and human control

The orchestration layer includes an executable compiled LangGraph `StateGraph` with requirement,
quotation, evaluation, conflict, clarification, scoring, recommendation, approval, and fail-safe
nodes. The SQL workflow service is the durable execution adapter. Its public start contract accepts
only an idempotency key and complete quotation/vendor identifier sets; the service reconstructs all
requirements, vendor facts, quotation values, and page evidence from tenant-owned SQL rows. It then
condenses pure preprocessing stages and commits evaluation, conflict, ranking, and approval
transitions one at a time with an application checkpoint and audit event. Each checkpoint has a
canonical SHA-256 state hash. Vendor evaluation
uses a bounded semaphore and timeout; one vendor failure is isolated from the others. Conflict
resolution is capped at two clarification attempts, and the overall workflow has an iteration limit.

Every clarification send is approval-gated. Only a fully bound `recommend_vendor` outcome enters
`awaiting_approval`; `insufficient_evidence` finishes without an actionable approval and records a
manual-review warning. Approval tokens are random, stored only as hashes, expire, are single-use,
and are bound to hashes of both the exact vendor/quotation/amount/currency/score action and mutable
procurement request. The service rechecks that action against the current tenant-owned quotation
before deciding. Editing selects another eligible persisted rank and creates a new approval instead
of trusting caller-supplied financial fields. Approval creates an internal purchase-order
**draft** with `executed=false`; it does not contact a vendor or create a financial commitment.

Audit events form a per-tenant, per-workflow hash chain. Each event records actor, node/tool,
sanitized inputs and output summary, status, duration, retry count, previous hash, and event hash.
`GET /api/v1/workflows/{id}/audit` verifies the chain, while the SSE endpoint exposes progress.
The live browser deliberately polls the authenticated workflow GET endpoint with its bearer header:
native `EventSource` cannot attach that header safely. The SSE route remains available to clients
whose transport can authenticate the request.

## MCP boundary

Vendor, quotation, policy, procurement, and communication services are independent FastMCP
processes with typed inputs and a shared success/error envelope. Their runtime enforces demo
identity, roles, timeout, JSON-safe output, structured errors, idempotency, correlation IDs, and
auditable execution. HTTP transports enable DNS-rebinding protection and configurable allowed
hosts/origins. The communication service writes only to a mock inbox. See
[MCP contracts](mcp-contracts.md).

## Health and failure behavior

- `/health/live` proves that the API process can answer.
- `/health/ready` probes the configured database, cache, and document store with bounded timeouts.
- `memory://` is a healthy local cache profile; SQLite is the local SQL profile.
- In production, configuration validation requires PostgreSQL, Redis/Valkey, a strong JWT secret,
  and non-localhost CORS origins.
- Unknown workflow nodes, corrupt checkpoints, node timeouts, and iteration exhaustion fail closed
  with a persisted failure status and audit event.

## Current limitations and extension points

- Live browser login, tenant workspace, request/requirement persistence, quotation upload, bounded
  workflow start/poll, clarification, session expiry, and approval decisions are integrated. Vitest
  covers these client journeys, but Playwright end-to-end, automated accessibility, and a real
  browser/device matrix are not configured or executed in this environment.
- The repository provides an executable compiled LangGraph topology and a condensed SQL transition
  executor for durable API runs. Checkpoints and audit commits are application-managed rather than
  delegated to a LangGraph checkpointer; topology changes must therefore update and test both
  representations.
- MCP stores and demo credentials are process-local reference adapters. They and the fixed demo seed
  are deliberately excluded from the production Render baseline; production must add transactional
  data adapters and OAuth-authenticated identities before deploying MCP services.
- Local rate limiting is per process. Multi-worker production needs a gateway or Redis-backed
  limiter.
- OCR requires host Tesseract plus the `ocr` optional dependency. Absence is reported explicitly.
- External vendor messaging and financial-system execution are intentionally out of scope. The
  built-in side effects are a mock inbox and an unexecuted PO draft.
- Public deployment and live PostgreSQL/Redis readiness depend on credentials and managed services;
  deployment configuration is provided, but those external checks are not implied by local tests.

For the data model, state machine, security boundary, and operations, continue with
[Database ER diagram](database-er.md), [Workflow](workflow.md), [Security](security.md), and the
deployment guide.
