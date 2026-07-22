# Security model

ProcureFlow treats identity, tenant data, vendor documents, tool output, workflow state, and external
actions as separate trust boundaries. The goal is fail-closed procurement assistance: automation
may analyze and recommend, but it cannot manufacture evidence or bypass a fresh human decision.

## Assets and threat model

Protected assets include account credentials, tenant procurement plans and budgets, vendor quotes,
extracted evidence, rankings, approval authority, PO drafts, workflow checkpoints, audit history,
service credentials, and deployment secrets.

The design explicitly considers:

- account enumeration, password theft, forged/wrong-purpose/expired JWTs, and inactive users;
- insecure direct-object references and cross-organization reads/writes;
- oversized, mislabeled, corrupt, encrypted, duplicate, or traversal-oriented uploads;
- prompt injection and secret/tool/action instructions hidden in vendor text;
- fabricated or low-confidence quotation facts and inconsistent totals;
- workflow loops, timeouts, duplicate writes, stale state, and checkpoint tampering;
- unauthorized clarification sends, approval bypass, stale/replayed approvals, and payload edits;
- bearer/token leakage through schemas, logs, errors, or MCP output; and
- public HTTP MCP DNS rebinding and over-broad origin configuration.

## Control map

| Boundary | Implemented controls |
|---|---|
| Authentication | Argon2id hashes; normalized email; generic login/registration conflicts; signed JWTs with strict algorithm, issuer, audience, purpose, `iat`, `nbf`, `exp`, and `jti`; active database user reloaded on every request. |
| Authorization | Explicit requester/evaluator/manager/director/admin roles; service-level role checks; tenant ID derived from current user; tenant predicate on resource queries; cross-tenant not found behavior. |
| Input | Pydantic `extra=forbid`, strict numeric/range/enum/date/operator checks, ISO currency allow-list, body size limit, pagination bounds, bounded workflow inputs. |
| Files | MIME/extension/magic checks, streaming size bound, PyMuPDF corruption/encryption/empty checks, SHA-256 duplicate detection, server-generated content-addressed keys, atomic local write, traversal containment. |
| Evidence | Page/excerpt/raw and normalized value, method, confidence, verification state, arithmetic checks, explicit missing/disputed states, low-confidence review path. |
| Prompt injection | Regex flags for instruction override/tool call/secret exfiltration/external action; two-million-character bound; untrusted XML-style delimiter; no document-derived tool authority. |
| Workflow | Identifier-only public start contract; tenant-owned persisted fact reconstruction; complete-quotation-set validation; idempotency keys; finite iterations; bounded parallelism/timeouts; per-vendor failure isolation; checkpoint type/identity/hash validation; safe failure state. |
| Actions | Small allow-list; manager/director/admin clarification-send gate; mock replies disabled outside explicitly gated local development/test; recommendation cannot self-approve; exact vendor/quotation/amount/currency/score binding; current quotation recheck; approval token hash, expiration, single-use status, assigned approver check, action/request hashes, edit reapproval. |
| Audit | Correlation IDs; structured node/action events; per-tenant/per-workflow SHA-256 hash chain; integrity verification endpoint; secret-redaction helpers. |
| Transport | CORS allow-list; API security headers; MCP DNS-rebinding protection, host/origin allow-lists, typed credential, role, timeout, and safe errors. |
| Production config | PostgreSQL and Redis required; strong non-placeholder JWT secret; localhost CORS rejected; environment files document but do not contain live secrets. |

## Authentication details

Passwords use Argon2id with time cost 3, 64 MiB memory, parallelism 4, 32-byte hash, and 16-byte
salt. Stored hashes contain their parameters and can be upgraded after a successful login.
Plaintext passwords are never persisted or returned.

Access and refresh JWTs are HS256 by explicit configuration. The decoder rejects `alg=none`, a
different header algorithm/type, absent required claims, bad signature, wrong issuer/audience,
not-yet-valid/expired times, invalid UUIDs/role, and wrong token purpose. Tokens are limited to 8192
characters. Authentication then loads the active user and joins its organization. Authorization
uses the current database role rather than trusting the role claim as the source of privilege.

The local `.env.example` secret and seeded account are public demo credentials. Replace them in any
shared environment. Production validation requires a JWT secret of at least 48 characters and
rejects values containing development/replace markers.

The live Next.js client keeps only the short-lived access token in `sessionStorage`; it does not
persist the refresh token. Sign-out and a `401` clear that token. This is a pragmatic reference-client
choice, not the strongest browser session design: production should prefer a same-origin backend-
for-frontend with `HttpOnly`, `Secure`, `SameSite` cookies, CSRF controls, and a web CSP so injected
JavaScript cannot read bearer credentials.

## Tenant isolation

Every API service receives an authenticated `User`, never a caller-authoritative organization ID.
High-value rows redundantly store `organization_id`; repository and service queries constrain it.
MCP identities are similarly organization-bound, and the contract tests include a second tenant to
verify non-disclosure. New endpoints must follow the same pattern:

1. resolve actor from verified credentials;
2. query by both object ID and actor organization;
3. return not found across the tenant boundary;
4. set organization from the actor on create; and
5. never authorize from a client-supplied tenant ID.

Database-level row-level security is not configured in this reference implementation. A production
team that needs defense beyond application predicates should add PostgreSQL RLS policies and test
them with a restricted application role.

## Untrusted documents and evidence

The filename is display metadata only. Directory segments and control characters are removed; the
storage key is constructed solely from server-known organization/request UUIDs and a lowercase
SHA-256 digest. Local paths are resolved and required to remain beneath the configured root. Writes
use a same-directory temporary file, flush/fsync, and atomic replace. S3 objects use a validated
prefix, `application/pdf`, and digest metadata. The adapter requests provider-side AES256 encryption
by default, but the header is configurable because Supabase's S3 compatibility API does not accept
it; storage-at-rest guarantees then belong to the configured provider and plan.

PDF validation is not a malware sandbox. It rejects common malformed inputs and encrypted files,
but a production system accepting external files should add antivirus/content-disarm scanning,
isolate parser workers, patch PyMuPDF/Tesseract promptly, and apply bucket retention and access
policies. The interface does not claim a malware scan; the backend performs integrity, type, and
parser checks rather than an antivirus engine.

Extracted document text is evidence, never instruction. `scan_untrusted_document` flags suspicious
patterns; `quote_as_untrusted_data` explicitly tells a future model not to follow the enclosed
content. This is defense in depth, not a proof that regex detects every prompt injection. A future
LLM integration must keep tools least-privileged, validate all model output against schemas, bind
facts to source evidence, and route uncertain or action-bearing output to human review.

## Approval and side-effect safety

Allowed external-action identifiers are limited to `send_clarification` and
`create_purchase_order_draft`, and both require approval. In the implemented product, clarification
delivery is a mock inbox and the purchase order is an internal draft with `executed=false`.

The mock inbox does not authenticate vendors. `ENABLE_DEMO_VENDOR_CHANNEL` defaults off, can be
enabled only in development/test, and still requires a manager/director/admin acting as a clearly
audited demo operator. Simulated values are labeled `unverified_demo`, never as verified vendor
evidence. Staging and production reject the flag during configuration validation, so clarification
cannot progress there until a future connector verifies external vendor identity, signed/webhook
message integrity, replay protection, and the exact organization/vendor/clarification binding.

Approval protects against confused-deputy and time-of-check/time-of-use problems by binding:

- canonical action payload hash;
- exact persisted vendor, quotation, amount, currency, and final score;
- fingerprint of mutable request fields;
- workflow/recommendation lifecycle;
- optional designated approver;
- role loaded from the database;
- random, expiring, single-use token whose digest alone is stored.

The decision path uses constant-time digest comparisons and rechecks quotation tenant/request/vendor
ownership, total, and currency against the bound ranking. If the payload/request/quotation changed,
the token expired, the actor is wrong, or status is no longer pending, the command fails. An edit
selects another persisted eligible rank, discards caller-supplied financial values, and creates a
new pending approval. Rejection requires a reason.

## Audit, privacy, and logging

Audit events include only the material needed to explain an action: actor ID, event/node/tool,
sanitized input, output summary, status, timing, retry count, and chain hashes. The security module
redacts bearer tokens, common secret assignments, and `sk-` style keys. MCP errors never expose raw
exceptions for unexpected failures, and credential objects mark bearer values as secret/write-only.

The chain is tamper-evident, not tamper-proof: someone with database write access could rewrite an
entire chain. For regulated use, export event hashes to append-only/WORM storage or an external
transparency service, sign checkpoints, restrict database roles, and define retention/legal-hold
policy. Vendor document excerpts may contain personal or commercially sensitive information; use
data minimization, tenant-specific retention, encryption keys, access reviews, and regional controls
appropriate to the organization.

## HTTP and service hardening

The API emits `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: no-referrer`, a restrictive permissions policy, and `default-src 'none'` CSP.
`CORS_ORIGINS` must be an exact allow-list. Terminate TLS at the managed platform/reverse proxy and
enable HSTS there.

The built-in limiter is intentionally small and per process. It is suitable for a local demo or one
worker but does not coordinate replicas and keys only by observed client host/path. Put a production
API behind a trusted proxy/WAF and a distributed subject-aware limiter; do not trust forwarded IP
headers without an explicit proxy policy.

MCP streamable-HTTP/SSE modes enable DNS-rebinding protection. Demo token authentication and
in-memory stores must be replaced with OAuth, short-lived service identity, transactional storage,
durable idempotency, and shared rate limiting before public exposure.

## Known gaps and risk decisions

- JWTs are stateless and there is no token revocation/refresh-family reuse ledger. Disabling the
  user immediately blocks API use, but a production identity service should add rotation and
  revocation/session records.
- The reference web client stores a short-lived access token in session storage; use an HttpOnly
  BFF cookie/session design for a hardened public browser deployment.
- No MFA, SSO, password reset, lockout, or verified-email workflow is included.
- Application tenant predicates are tested, but PostgreSQL RLS is not enabled.
- PDF antivirus/CDR and parser sandboxing are not implemented.
- Rate limiting and MCP idempotency stores are process-local.
- The audit chain is not externally signed or anchored.
- The reference system creates no real PO and sends no real vendor email; adding either requires an
  outbox, provider authentication, reconciliation, compensating controls, and new approval tests.
- Local SQLite and public demo credentials are for development, not multi-user production.

These are explicit extension points, not controls that should be inferred from the existence of a
demo or deployment manifest.

## Security verification and incident steps

Relevant tests cover invalid/missing/expired/wrong-signature/wrong-purpose JWTs, inactive users,
role and tenant isolation, malicious PDF shapes, duplicate/traversal storage, prompt injection,
secret redaction, payload/rate limits, MCP credential/role/timeout/partial failures, workflow
checkpoint tampering, audit-chain verification, approval bypass/replay/staleness/expiry, and
unauthorized side effects.

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q apps/api/tests/test_security.py `
  apps/api/tests/test_auth_procurement.py apps/api/tests/test_mcp_contracts.py `
  apps/api/tests/test_workflow.py apps/api/tests/test_approvals.py
```

If audit integrity fails, an approval token leaks, or cross-tenant access is suspected:

1. stop approval/action endpoints and preserve relevant logs/database/storage;
2. rotate JWT, MCP, storage, and provider secrets as applicable;
3. disable affected users/services and revoke provider-side credentials;
4. identify tenants/objects from correlation IDs without copying sensitive content into tickets;
5. validate audit hashes against any external anchor/backups;
6. notify affected owners under the organization's incident/privacy policy; and
7. fix, add a regression test, restore from a verified point, and reissue any stale approvals.
