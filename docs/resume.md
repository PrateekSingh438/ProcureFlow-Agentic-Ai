# Resume and interview guide

Use these assets only for work you can explain and demonstrate. Metrics below come from the seeded,
deterministic synthetic benchmark in `packages/evaluation/results/baseline.json`; they are regression
results, not customer-production claims. Public deployment is not implied by the presence of
deployment configuration.

## One-line project summary

Built ProcureFlow, an evidence-first procurement platform that converts vendor PDFs into page-cited
comparisons, deterministic rankings, bounded clarification workflows, and approval-bound purchase
order drafts using Next.js, FastAPI, SQLAlchemy, checkpointed graph orchestration, and FastMCP.

## Resume bullets

Choose three to five that match the target role.

- Architected a tenant-isolated procurement platform across Next.js 15, FastAPI, SQLAlchemy,
  PostgreSQL/SQLite, and five independent FastMCP services, covering request intake, PDF evidence,
  vendor ranking, clarification, approval, and tamper-evident audit flows.
- Designed evidence-first quotation extraction that retains normalized/raw values, source page and
  excerpt, method, confidence, and verification state; achieved 1.00 synthetic field F1, numeric/date/
  currency accuracy, and evidence-page accuracy across a deterministic 100-quotation benchmark.
- Implemented bounded parallel vendor evaluation with per-task timeout/failure isolation, durable
  SHA-256-verified checkpoints, idempotent starts, finite loops, cancellation, and SSE progress;
  measured 46.1 ms average and 51.1 ms p95 workflow latency in the local synthetic runner.
- Built deterministic five-dimension scoring with mandatory disqualification and stable tie-breaking;
  recorded 1.00 synthetic top-1 accuracy, NDCG@3, tie handling, and disqualified-vendor exclusion
  across 25 request scenarios.
- Engineered human-in-the-loop action safety with manager/director/admin gates, one-use expiring
  approval tokens, immutable payload/request hashes, stale/replay defense, edit-and-reapprove, and
  an internal PO draft that never executes an external purchase.
- Hardened untrusted PDF processing with MIME/extension/magic validation, encrypted/corrupt/empty
  rejection, SHA-256 duplicate detection, page-stable PyMuPDF extraction, optional OCR, atomic
  content-addressed storage, and traversal-safe local/S3 adapters.
- Created shared MCP contracts for 29 business tools plus five health tools across vendor,
  quotation, policy, procurement, and mock communication services, with typed inputs, tenant-aware
  roles, structured retryability, correlation IDs, timeouts, and idempotency.
- Implemented prompt-injection isolation, secret redaction, allow-listed actions, per-route payload/
  rate limits, strict JWT purpose/issuer/audience checks, Argon2id password hashing, and tenant
  non-disclosure; passed all 30 seeded synthetic safety cases for injection, unauthorized actions,
  approval bypass, leakage, and malicious-file behavior.
- Built a reproducible evaluation harness spanning 25 requests, 100 quotations, 15 policies, 10
  conflict sets, 10 scanned cases, 10 malformed cases, and six ablations; regression gates cover
  extraction, validation, ranking, trajectory, safety, cost, and latency.
- Delivered a no-Docker Windows developer path with automated PowerShell setup, SQLite, in-process
  cache, Alembic migrations, seeded demo data, health/readiness probes, and production-oriented
  Render Free, Vercel Hobby, PostgreSQL, Redis, and S3-compatible free-tier configuration.

## Portfolio description

ProcureFlow explores how to make an agentic workflow useful in a high-consequence domain without
confusing fluency with authority. The system treats vendor documents as untrusted evidence,
normalizes facts into strict schemas, performs deterministic validation and scoring, and retains a
page citation for every extracted field. Graph state is checkpointed and hash-verified after each
node. Missing or contradictory evidence pauses the run for an approval-gated clarification. A
recommendation cannot execute itself: a privileged human must approve a token bound to the exact
payload and current request, after which the system creates only an unexecuted PO draft.

The repository includes a polished offline product tour, a production-style FastAPI domain API,
five typed MCP services, adversarial tests, a deterministic benchmark, and no-Docker deployment
instructions. Its explicit production gaps—real identity/OAuth, distributed rate limits, malware
sandboxing, externally anchored audit, and ERP/email adapters—are documented rather than hidden.

## Technical talking points

### Why deterministic rules and not an LLM for everything?

Currency validation, totals, date ordering, eligibility, scoring, and tie-breaking have exact
answers. Deterministic code makes them testable and reproducible. A model is most useful for
semantic extraction or explanation, but its output must pass schemas and cite evidence before it
can affect scoring. ProcureFlow runs without an AI key so the safety baseline remains available.

### Why copy organization ID onto many rows?

It allows every high-value read to be constrained directly by tenant and supports tenant-oriented
indexes. The service still validates aggregate relationships. This is application-level defense in
depth; PostgreSQL RLS is the next layer for stricter production deployments.

### Why a hash chain and checkpoint hash?

The checkpoint hash detects changed workflow state before resume. The event chain detects deletion,
reordering, or modification inside a workflow history. Neither is externally immutable; a database
administrator could rewrite a complete chain, so regulated deployments should anchor hashes to
append-only or signed external storage.

### Why are approval tokens separate from login tokens?

A login proves identity; an approval token proves intent for one exact action at one point in time.
Binding the action payload and mutable request fingerprint prevents a valid user session from being
reused to approve changed terms. Expiration and one-use state prevent replay.

### Why five MCP services?

Vendor, quotation, policy, procurement, and communication have different data, roles, side effects,
and failure behavior. Separate servers narrow tool authority and let communication stay approval-
gated. A shared envelope preserves consistent timeout, retry, audit, and correlation semantics.

### What does “agentic” mean here?

The workflow selects and sequences bounded work, fans out vendor evaluation, detects when it lacks
evidence, requests clarification, resumes from checkpoints, ranks candidates, and routes to human
approval. It does not mean unconstrained autonomy: loops, tools, timeouts, schema, and side effects
are all bounded.

## Interview questions and concise answers

### 1. Walk me through the architecture.

The browser uses a Next.js workspace. FastAPI owns authentication and the procurement domain.
SQLAlchemy/Alembic persist tenant data, evidence, workflow checkpoints, approvals, and audit events.
PDFs go to content-addressed local or S3 storage. A graph-style workflow runs deterministic
evaluation/conflict/scoring nodes. Five FastMCP processes provide typed tool boundaries. SQLite and
memory cache make local setup Docker-free; production config switches to PostgreSQL and Redis.

### 2. How do you stop cross-tenant data access?

I derive organization from the current active user and pair it with the resource ID in queries.
Create operations ignore client tenant authority. Cross-tenant access returns not found. Models copy
organization onto sensitive aggregates and tests create a second tenant. PostgreSQL RLS would be a
production hardening step.

### 3. How is extraction evidence-first?

The parser preserves one-based pages. Every extracted field stores raw and normalized values, unit,
source document/page/excerpt, confidence, method, and verification state. Missing or inconsistent
values remain explicit and can force insufficient evidence. The UI can open evidence from a
comparison rather than displaying an unsupported conclusion.

### 4. What happens to a scanned or bad PDF?

The boundary validates MIME, extension, header magic, size, encryption, corruption, and emptiness.
Image-only pages optionally use Tesseract; missing OCR is a named state. The file digest prevents
tenant duplicates and determines a traversal-safe key. Production should still add antivirus/CDR
and parser isolation because validation is not a malware sandbox.

### 5. How is the ranking reproducible?

Weights have exactly five dimensions and total 100. Scores are Decimal-normalized and rounded half
up to two decimals. Mandatory failures or unavailable exchange rates disqualify. The stable sort is
final, technical, commercial, name, then ID. The benchmark includes tie and disqualification cases.

### 6. How does parallelism fail safely?

An asyncio semaphore bounds concurrent vendors. Each call has a timeout, and gather converts one
vendor failure to structured state instead of cancelling all vendors. The containing node also has
a timeout. The run checkpoints errors, applies an overall iteration cap, and never ranks failed
evaluations as successful.

### 7. What does resume validate?

State has a schema version and required typed fields. The loader compares checkpoint hash, version,
workflow ID, organization ID, and request ID. Corruption moves the workflow to a safe failed state.
Pending clarification blocks resume, and terminal workflows cannot resume.

### 8. How do clarification loops terminate?

Questions are deduplicated by vendor/field, the generator permits at most two attempts, and the
workflow has its own maximum iteration count. Unresolved evidence is retained and the recommendation
becomes insufficient evidence; it is never silently dropped.

### 9. How do you prevent approval replay or stale approval?

I store only a digest of a random token and require pending status, correct assignee/role, non-expiry,
constant-time token match, unchanged payload hash, unchanged request fingerprint, and awaiting-
approval workflow state. Decision consumes the status. An edit issues a new token.

### 10. What is prompt-injection defense in this design?

Vendor text has no authority. I scan for common hostile patterns, bound and delimit it as untrusted
data, validate output with strict schemas, require source evidence, keep tools role-limited, and gate
side effects. Regex is not complete, so least privilege and human review remain the primary controls.

### 11. How do MCP retries avoid duplicate writes?

Each write has an organization/operation/key scope and a fingerprint of canonical input. A repeat
with identical input returns the stored result; a changed payload conflicts. Error envelopes state
whether retry is safe and may include a partial-result marker. Production would move the ledger from
memory into the transaction database.

### 12. Why does the audit endpoint return an integrity flag?

It recomputes each event hash and previous link rather than assuming stored values are correct. A
false result is an operational stop condition for approval. It is transparent about the guarantee:
tamper-evident inside the database, not externally immutable.

### 13. How did you evaluate the system?

I built a seeded synthetic dataset and deterministic runner with extraction, validation, ranking,
trajectory, safety, performance, model-routing, orchestration, parallelism, conflict, evidence, and
MCP ablations. A committed baseline makes regressions reviewable. I would add labeled real-world,
privacy-cleared quotes and confidence intervals before claiming external validity.

### 14. What would you do before production?

Verify managed PostgreSQL/Redis/S3 migrations and backups; integrate the browser with production
SSO/session controls; replace MCP demo auth/stores with OAuth and transactions; add distributed
rate limiting, antivirus/CDR and parser sandboxing, external audit anchoring, observability/SLOs,
secrets rotation, penetration testing, and controlled ERP/email outboxes.

### 15. What trade-off are you most proud of?

Keeping the demo deterministic and keyless while retaining production-shaped interfaces. It makes
the critical safety properties testable on every laptop and prevents a provider outage or model
change from weakening validation, scoring, approval, or audit behavior.

## STAR story outline

**Situation:** Procurement recommendations combine ambiguous prose, inconsistent vendor PDFs, and
high-consequence external actions.

**Task:** Build an end-to-end reference product that is useful for evaluation while keeping evidence,
tenant isolation, repeatability, and human authority explicit.

**Action:** Split exact rules from semantic work; designed typed models and source evidence;
implemented secure PDF ingestion, deterministic scoring, bounded checkpointed orchestration, five
MCP boundaries, one-use approval binding, hash-chained audit, adversarial tests, and a 100-quotation
benchmark; added no-Docker setup and production-oriented adapters.

**Result:** A reproducible product demo and API with perfect results on its committed deterministic
regression targets, measurable latency/cost/ablation outputs, and documented limitations for the
next production increment.

## Honest metric phrasing

Say “1.00 on the committed deterministic synthetic benchmark,” not “100% accurate.” Say “local
benchmark p95,” not “production p95.” Say “deployment-ready configuration,” not “deployed,” unless a
public URL, migrations, health, and smoke workflow were actually verified. This precision makes the
engineering story stronger in an interview.
