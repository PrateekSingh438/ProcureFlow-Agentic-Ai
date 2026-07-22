# Deployment guide (free tiers, native runtimes, no Docker)

ProcureFlow's checked-in hosted path is designed for a portfolio/demo deployment with no paid
model API and no paid deployment resource:

- web: [Vercel Hobby](https://vercel.com/docs/plans/hobby);
- API: [Render Free web service](https://render.com/docs/free);
- database: [Neon Free PostgreSQL](https://neon.com/pricing);
- cache: [Upstash Redis Free](https://upstash.com/pricing/redis);
- documents: [Supabase Storage Free](https://supabase.com/pricing) through its S3-compatible API.

Provider terms and quotas can change. Select the named free plan, do not enable automatic
upgrades, and do not attach a payment method to the Render workspace. Neon Free requires no credit
card, Upstash Free is a distinct non-usage-billed plan, Supabase does not charge over-usage while a
project remains on Free, and Vercel Hobby stops or restricts features at its caps. This profile is
appropriate for a demo, not for confidential procurement data or an availability SLA.

The application does not call OpenAI, Grok, or another hosted model. Requirement extraction,
quotation extraction, evidence matching, and scoring are deterministic, so no AI API key is
needed. The xAI/Grok API is usage-priced and is intentionally not part of this zero-cost path.

## Local release rehearsal

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup-local.ps1
.venv\Scripts\python.exe scripts/seed_demo.py
powershell -ExecutionPolicy Bypass -File scripts/dev.ps1
```

The local `.env.example` selects SQLite and the in-process cache. Uploaded PDFs are stored under
`data/documents`. Stop the foreground script with Ctrl+C; its `finally` block stops both jobs.

Before release, run:

```powershell
.venv\Scripts\python.exe -m alembic -c apps/api/alembic.ini upgrade head
.venv\Scripts\python.exe -m pytest -q -c apps/api/pyproject.toml apps/api/tests
npm run check
.venv\Scripts\python.exe scripts/run_evaluation.py
```

## 1. Create the free backing services

### Neon Free PostgreSQL

Create a Neon Free project and copy its pooled connection string. For the Python async driver,
change the scheme to `postgresql+asyncpg://`, change `sslmode=require` to `ssl=require`, and remove
`channel_binding=require` if Neon included it. The resulting value becomes `DATABASE_URL`.

Example shape (never commit the real value):

```text
postgresql+asyncpg://USER:PASSWORD@HOST/DB?ssl=require
```

### Upstash Redis Free

Create a Free Redis database and copy its TLS connection URL, not the REST URL. Set that full
`rediss://default:...` value as `REDIS_URL`.

### Supabase Storage Free

Create a Supabase Free project and a private `procureflow-documents` bucket. In **Storage →
Configuration → S3**, enable the S3 protocol and generate server-only S3 access keys. These keys
bypass Storage RLS and must never be exposed to the browser. Copy the direct storage endpoint and
region shown in the dashboard, then configure:

```text
DOCUMENT_STORAGE_BACKEND=s3
S3_BUCKET=procureflow-documents
S3_REGION=YOUR_PROJECT_REGION
S3_ENDPOINT_URL=https://PROJECT_REF.storage.supabase.co/storage/v1/s3
S3_PREFIX=documents
S3_ADDRESSING_STYLE=path
S3_SERVER_SIDE_ENCRYPTION=
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
```

Supabase's S3 endpoint requires path-style addressing and does not implement the
`x-amz-server-side-encryption` request header, which is why the last two settings are explicit. The
Free plan currently includes 1 GB of files and 5 GB of cached egress; over-usage is restricted
instead of billed while the project remains Free. Free projects can pause after a week without
activity. Do not use Render local storage for real uploads: its free web-service filesystem loses
data when the service spins down, restarts, or redeploys.

The adapter creates tenant/request/content-hash keys, rejects traversal, applies PDF content type,
and never returns storage credentials to the browser. It can request provider-side AES256
encryption where supported; Supabase's S3 compatibility layer requires that optional header to be
disabled. Readiness checks database, cache, and bucket access, so bad credentials fail visibly.

## 2. Deploy the API on Render Free

Import this GitHub repository as a Render Blueprint. The root `render.yaml`:

- explicitly selects `plan: free` and the native Python runtime;
- provisions only one web service—no paid disk, database, cache, worker, or cron service;
- installs the API's S3 extra without Docker;
- runs Alembic before the server in the start command;
- fails startup if a migration fails; and
- exposes `/health/ready` as its health check.

Render's pre-deploy command is a paid-web-service feature, so the free Blueprint deliberately runs
the idempotent migration before Uvicorn on every process start. Provide every environment variable
marked `sync: false`:

```text
DATABASE_URL=<Neon async URL from step 1>
REDIS_URL=<Upstash TLS URL from step 1>
CORS_ORIGINS=["https://YOUR-VERCEL-PROJECT.vercel.app"]
S3_BUCKET=...
S3_REGION=...
S3_ENDPOINT_URL=...
S3_ADDRESSING_STYLE=path
S3_SERVER_SIDE_ENCRYPTION=
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
```

The Blueprint generates `JWT_SECRET_KEY`; never replace it with the example value. It starts with
no fixed users or credentials. Register the first organization through the application. Never run
`scripts/seed_demo.py` against this environment because its public fixed login exists only for the
disposable local demo.

Render Free sleeps after inactivity and can take about a minute to wake. It also has monthly
runtime, build, and bandwidth limits. Keep **no payment method attached** so excess bandwidth or
pipeline usage suspends service instead of being billed; a pipeline spend limit is not a substitute
for this rule. These limitations are why this is a demo deployment rather than production
infrastructure.

## 3. Deploy the frontend on Vercel Hobby

Import the same GitHub repository into Vercel, select `apps/web` as the Root Directory, and keep the
detected Next.js configuration. Add:

```text
NEXT_PUBLIC_API_URL=https://YOUR-RENDER-SERVICE.onrender.com
NEXT_PUBLIC_DEMO_MODE=false
```

Redeploy the frontend, copy its exact HTTPS origin into the API's `CORS_ORIGINS`, and redeploy the
API. Do not expose database, cache, JWT, storage, MCP, or provider secrets through any
`NEXT_PUBLIC_*` variable. Vercel Hobby is intended for personal/non-commercial use and has usage
caps; confirm that this project fits those terms.

## 4. Verify the hosted journey

1. Open `/health/live` and `/health/ready` on the Render URL; both must return success.
2. Register a new organization and sign in through the Vercel URL.
3. Create a request, confirm its extracted requirements, and upload at least two PDFs.
4. Start evaluation and verify the evidence-backed, persisted recommendation.
5. Approve the exact bound vendor/quotation/amount/currency action and confirm the PO draft.
6. Inspect the audit trail, then sign out and sign back in to verify persistence.

The web app polls the authenticated workspace while it is open. A cold Render service can delay the
first request; retry after it wakes rather than switching the frontend to demo mode.

## Production safeguards

Production configuration validation refuses SQLite, the in-process cache, weak placeholder JWT
secrets, and non-exact or non-HTTPS CORS origins. Use a generated JWT secret of at least 48
characters. Rotate it only with a coordinated session reset.

The five MCP processes are independently runnable over stdio, SSE, or streamable HTTP, but the free
Blueprint deliberately does not deploy them. Their bundled identities and stores are demo-only.
Add a network deployment only after replacing those adapters with verified OAuth, tenant-bound
transactional persistence, durable idempotency/rate limits, and exact `MCP_ALLOWED_HOSTS` and
`MCP_ALLOWED_ORIGINS`. The communication service remains a mock inbox unless a separately reviewed
provider adapter is installed.

## Migration, monitoring, and rollback

1. Export PostgreSQL and object storage before a risky migration.
2. Deploy; the start command runs `alembic upgrade head` before accepting traffic.
3. Verify readiness, registration/login, request creation, upload, evaluation, and approval.
4. Monitor readiness, 5xx rate, p95 latency, dependency quotas, object-storage usage, and restarts.
5. On application failure, roll back the application release first. Downgrade the schema only when
   the migration notes confirm that data loss is acceptable.
6. `alembic downgrade 20260721_0001` removes all post-bootstrap procurement data; take a verified
   backup before doing so.

The audit chain detects row mutation but is not a backup. Do not upload real vendor-confidential
documents to a free portfolio deployment.

No paid-platform deployment manifest is part of the checked-in release path.
