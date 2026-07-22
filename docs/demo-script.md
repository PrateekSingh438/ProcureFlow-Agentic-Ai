# Five-minute demo script

This script uses the deterministic Next.js demo workspace, so the product story is repeatable with
no cloud account, Docker daemon, AI key, or real vendor contact. The API can run beside it for live
health/OpenAPI proof. Never use a real vendor document or credential in a recorded public demo.

## Before recording

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup-local.ps1
.\.venv\Scripts\python.exe scripts/seed_demo.py
powershell -ExecutionPolicy Bypass -File scripts/dev.ps1
```

Confirm:

- `http://localhost:3000` opens at 1440×900 or a similar desktop viewport;
- `http://localhost:8000/health/ready` reports SQLite and memory cache `ok`;
- the browser has no password manager popup or personal bookmarks visible;
- `NEXT_PUBLIC_DEMO_MODE` is unset or not `false`; and
- browser zoom is 100% and the left navigation fits without scrolling.

The seeded API account is `demo@procureflow.local` / `ProcureFlowDemo!2026`. Use those credentials
to show the live tenant projection, or choose **Explore seeded demo** for the fully deterministic
offline tour used by the timed script below.

## Recording script

### 0:00–0:30 — Problem and trust contract

**Screen:** Sign-in, then click **Explore seeded demo**.

**Say:**

> Procurement teams receive requirements in prose and vendor facts in inconsistent PDFs. ProcureFlow
> turns those inputs into a comparable recommendation, but its trust contract is more important than
> the automation: every fact retains evidence, uncertainty stays visible, and no purchase action can
> bypass a human.

Point out the deliberate demo-mode indicator. Explain that the tour is deterministic and does not
contact an external system.

### 0:30–1:10 — Operational dashboard

**Screen:** Dashboard.

**Say:**

> The dashboard is organized around next action. We can see active work, committed value, cycle time,
> and one request awaiting approval. Status and progress are legible without opening each request.

Open **Engineering laptops · Q3 refresh** (`PF-1048`). Briefly show the budget, owner, deadline,
requirements, and workflow timeline.

### 1:10–2:05 — Comparison and evidence

**Screen:** Request detail → vendor comparison.

**Say:**

> Three submissions are normalized across price, delivery, support, risks, and a deterministic
> weighted score. The lowest price does not automatically win: Juniper Ridge misses mandatory
> next-business-day support, while Aperture leads at 92 with the required terms evidenced.

Switch between vendors. Open **View source evidence** for Aperture.

> This number is not just model text. It carries the source page, exact excerpt, normalized value,
> and confidence. Lower-confidence fields remain review-required, missing data remains missing, and
> inconsistent arithmetic is flagged instead of repaired silently.

Avoid claiming that the backend includes antivirus. It validates file type/integrity, parser safety,
encryption state, digest, and storage paths; production antivirus/CDR is a documented extension.

### 2:05–2:50 — Conflict and clarification loop

**Screen:** Left navigation → **Clarifications**.

**Say:**

> Automation pauses when policy or evidence cannot decide. Here, the cheaper quote offers depot
> warranty instead of the mandatory on-site term. ProcureFlow explains why it is asking and records
> the human answer. Vendor communication is approval-gated and the demo uses a mock inbox, so a test
> can never email a real supplier.

Select the open question, enter:

```text
Do not substitute depot support. Keep next-business-day onsite support mandatory.
```

Click **Save answer & resume** and show the confirmation.

### 2:50–3:50 — Human approval boundary

**Screen:** Left navigation → **Approvals**.

**Say:**

> The recommendation is advisory until an authorized manager, director, or administrator approves.
> The backend binds a one-use expiring token to the exact action payload and the current request. If
> the request changes, the token becomes stale. Editing generates a fresh approval rather than
> mutating the previous one.

Point out the budget delta, score, evidence count, residual risk, and review checklist. Click
**Approve recommendation**, add `Evidence and expiry reviewed; proceed to internal draft`, and
confirm.

> Approval unlocks only an internal purchase-order draft. It does not email a vendor, send payment,
> or create a financial commitment.

Show the recorded-decision state and its “No external message or purchase order was sent” badge.

### 3:50–4:25 — Auditability and recovery

**Screen:** Left navigation → **Audit log**.

**Say:**

> Human and automated events share one timeline: evidence flags, clarifications, recommendation, and
> approval. In the API, these are chained by SHA-256 and the audit endpoint recalculates integrity.
> Workflow state is checkpointed after every node, with bounded concurrency, timeouts, cancellation,
> and a finite clarification loop.

Point out a recommendation or clarification event and its recorded actor, timestamp, and safe
detail. The interface intentionally offers no fake signed-export control; hash-chain integrity is
verified by the API audit response.

### 4:25–5:00 — Engineering proof and close

**Screen:** Split to `http://localhost:8000/docs` or `/health/ready`, then briefly show the repository
map or evaluation report.

**Say:**

> The product runs locally without Docker on SQLite and a memory cache, while production settings
> require PostgreSQL, Redis, a strong secret, strict CORS, and managed storage. Five independent MCP
> servers provide typed vendor, quotation, policy, procurement, and mock communication tools. A
> seeded benchmark covers 25 requests, 100 quotations, conflicts, OCR and malformed cases, injection,
> approval bypass, ranking, latency, and ablations. The result is evidence-first procurement with
> bounded automation and explicit human control.

End on the vendor comparison or architecture diagram, not a terminal.

## Optional live API proof after the five minutes

Use a separate terminal so the main demo remains smooth:

```powershell
$api = "http://localhost:8000"
$login = Invoke-RestMethod -Method Post -Uri "$api/api/v1/auth/login" `
  -ContentType "application/json" `
  -Body '{"email":"demo@procureflow.local","password":"ProcureFlowDemo!2026"}'
$headers = @{ Authorization = "Bearer $($login.access_token)" }
Invoke-RestMethod -Uri "$api/api/v1/procurement-requests" -Headers $headers
Invoke-RestMethod -Uri "$api/health/ready"
```

For a technical audience, show `packages/evaluation/results/baseline.json` and
`apps/api/tests/test_approvals.py` rather than extending the product tour.

## Recovery plan

| Failure | Recovery without breaking the story |
|---|---|
| Web API is unavailable | Default demo mode still works; state clearly that it is the deterministic product-tour adapter. |
| Sign-in appears stuck | Refresh once, then use a private window at `localhost:3000`. |
| Layout is clipped | Set zoom to 90–100% and hide browser bookmarks/devtools. |
| API readiness is degraded | Keep the UI tour, then explain the failed dependency from the readiness JSON; do not fake a green check. |
| Demo decision was already changed | Refresh the page to restore the deterministic workspace. |
| OCR is unavailable | Use the text-PDF path and explain that missing OCR is explicit; do not claim extraction succeeded. |
| Time is short | Keep evidence viewer, clarification, and approval. Skip dashboard statistics and optional API proof. |

## Claims to avoid

- Do not say a public deployment is live unless its URL and managed dependency checks were actually
  verified.
- Do not describe the demo UI records as production data or the UI tour as a live backend workflow
  unless live mode has been configured and tested.
- Do not call the PDF integrity checks antivirus.
- Do not call audit hashes a digital signature or immutable external ledger.
- Do not claim a real email, purchase order, or financial commitment is executed.
- Do not present deterministic synthetic benchmark accuracy as measured customer-production
  accuracy; pair every metric with its dataset context.
