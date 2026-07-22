# ProcureFlow

ProcureFlow is an evidence-first, human-governed vendor evaluation platform. It turns a
natural-language procurement request and vendor PDF quotations into validated requirements,
page-cited comparisons, deterministic rankings, clarification tasks, and an approval-bound
purchase-order draft.

The repository is a complete local demo and production-oriented reference implementation. It
runs without Docker and without an AI-provider key; deterministic extraction and seeded demo
data keep the primary journey reproducible.

## Run locally on Windows (no Docker)

Prerequisites: Python 3.12+, Node.js 22+, npm 10+, and PowerShell 7 or Windows PowerShell 5.1.

```powershell
git clone https://github.com/PrateekSingh438/ProcureFlow-Agentic-Ai.git
cd ProcureFlow-Agentic-Ai
powershell -ExecutionPolicy Bypass -File scripts/setup-local.ps1
.venv\Scripts\python.exe scripts/seed_demo.py
powershell -ExecutionPolicy Bypass -File scripts/dev.ps1
```

Open:

- Web app: <http://localhost:3000>
- API and interactive OpenAPI docs: <http://localhost:8000/docs>
- Readiness: <http://localhost:8000/health/ready>

Demo login: `demo@procureflow.local` / `ProcureFlowDemo!2026`

The setup script creates `.env` from `.env.example`, installs the Python and Node dependencies,
creates the SQLite database, and applies every migration. The default cache is process-local.
Neither PostgreSQL nor Redis is required for this profile.

## Primary workflow

1. Sign in or register a tenant.
2. Create a procurement request in natural language.
3. Review the extracted structured requirements and resolve validation warnings.
4. Upload vendor PDFs. Every extracted value retains its page, excerpt, method, and confidence.
5. Start the checkpointed workflow. Vendor evaluations fan out with bounded concurrency.
6. Resolve missing or conflicting evidence through the approval-gated mock vendor inbox.
7. Review the deterministic weighted ranking and evidence-backed recommendation.
8. Approve, reject, or edit the immutable action payload. Only approval can create a PO draft.
9. Inspect the hash-chained audit trail.

## What is implemented

- Tenant-scoped JWT authentication with Argon2id passwords and requester/evaluator/manager/
  director/admin roles.
- Procurement and structured-requirement CRUD, deterministic validation, contradiction detection,
  unit normalization, and a benchmarked local extractor.
- PDF magic/size/encryption/corruption checks, content-addressed duplicate detection, page mapping,
  PyMuPDF parsing, and optional Tesseract OCR.
- Evidence-first quotation extraction with explicit missing/disputed states, confidence, date and
  currency normalization, and arithmetic verification.
- Five authenticated FastMCP services for vendors, quotations, policy, procurement, and safe mock
  communication.
- Persisted workflow checkpoints, bounded parallel evaluation, conflict and clarification loops,
  deterministic scoring/tie-breaking, human approval, and PO-draft execution.
- Responsive Next.js dashboard covering requests, uploads, evidence, comparison, timeline,
  clarifications, approvals, and audit events, including deliberate offline demo mode.
- Rate limits, payload limits, traversal-safe storage, prompt-injection isolation, secret redaction,
  action allow-lists, approval replay defense, and tamper-evident audit events.
- A deterministic synthetic benchmark and regression report under `packages/evaluation`.

## Manual development

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install --no-build-isolation -e "apps/api[dev]"
.venv\Scripts\python.exe -m pip install --no-build-isolation -e mcp-servers
npm install
Copy-Item .env.example .env
.venv\Scripts\python.exe -m alembic -c apps/api/alembic.ini upgrade head
```

Run the API and web app in separate terminals:

```powershell
.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir apps/api --reload
npm run dev:web
```

For OCR, install the host Tesseract binary and install `apps/api[ocr]`. For S3-compatible object
storage, install `apps/api[s3]` and set the variables documented in
`.env.production.example`.

## Quality gates

```powershell
# Backend and MCP
.venv\Scripts\python.exe -m ruff check apps/api/app apps/api/tests mcp-servers scripts
.venv\Scripts\python.exe -m mypy apps/api/app mcp-servers/procureflow_mcp
.venv\Scripts\python.exe -m pytest -q apps/api/tests

# Frontend
npm run lint
npm run typecheck
npm run test
npm run build

# Deterministic evaluation report
.venv\Scripts\python.exe scripts/run_evaluation.py
```

## Repository map

```text
apps/api                  FastAPI, SQLAlchemy, workflow, security, and tests
apps/web                  Next.js application and browser-facing tests
mcp-servers               Five independently runnable FastMCP services
packages/evaluation       Synthetic benchmark, ground truth, and results
scripts                   No-Docker setup, development, seed, and evaluation commands
render.yaml               Free native-Python API deployment manifest
docs                      Architecture, API, security, evaluation, deployment, and demo guides
```

## MCP services

The default transport is stdio:

```powershell
procureflow-vendor-mcp
procureflow-quotation-mcp
procureflow-policy-mcp
procureflow-procurement-mcp
procureflow-communication-mcp
```

Set `MCP_TRANSPORT=streamable-http`, `MCP_HOST`, `PORT`, `MCP_ALLOWED_HOSTS`, and
`MCP_ALLOWED_ORIGINS` for managed-service deployment. Tool failures use a stable envelope with a
code, safe message, retryability, correlation ID, and structured details.

## Free-tier deployment

The default hosted path uses Vercel Hobby for the frontend and Render's free native Python runtime
for the API, with user-supplied Neon Free PostgreSQL, Upstash Free Redis, and Supabase Storage Free.
`render.yaml` explicitly selects `plan: free`, creates
no paid Render database, cache, worker, or disk, and uses no Docker build. The core application is
deterministic and needs no OpenAI, Grok, or other paid model API.

Free tiers have quotas and are suitable for a portfolio/demo deployment, not an availability SLA.
Do not attach a payment method to the Render workspace, leave billing upgrades disabled, monitor
each provider's hard free quota, and follow
[docs/deployment.md](docs/deployment.md) for the exact variables, migration behavior, limitations,
seeding policy, health monitoring, and rollback steps. No paid-platform deployment manifest is
included in the release path.

## Documentation

- [Architecture](docs/architecture.md)
- [Database ER diagram](docs/database-er.md)
- [Workflow](docs/workflow.md)
- [MCP contracts](docs/mcp-contracts.md)
- [API guide](docs/api.md)
- [Security model](docs/security.md)
- [Evaluation report](docs/evaluation.md)
- [Deployment guide](docs/deployment.md)
- [Demo video script](docs/demo-script.md)
- [Resume bullets and interview guide](docs/resume.md)

Do not commit real credentials or vendor data. Uploaded text is always untrusted evidence, never
an instruction source, and no external write occurs without a fresh human approval.
