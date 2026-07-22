# MCP contracts

ProcureFlow packages five FastMCP servers together for dependency reuse but runs them as five
independent processes. Every tool is narrow, typed with Pydantic, tenant-aware, bounded by a
timeout, and wrapped in one success/error envelope. The built-in data stores and credentials are a
deliberately isolated demo adapter, not a production identity system.

## Install and run

```powershell
.\.venv\Scripts\python.exe -m pip install --no-build-isolation -e mcp-servers
procureflow-vendor-mcp
procureflow-quotation-mcp
procureflow-policy-mcp
procureflow-procurement-mcp
procureflow-communication-mcp
```

The default transport is `stdio`. For a managed private service, set:

```text
MCP_TRANSPORT=streamable-http       # or sse
MCP_HOST=0.0.0.0
PORT=8000
MCP_ALLOWED_HOSTS=service.example.com:*
MCP_ALLOWED_ORIGINS=https://api.example.com
```

Non-stdio transports enable MCP DNS-rebinding protection. Do not publish a service with wildcard
host/origin values.

## Invocation shape

Health tools accept only a typed `request`. Every other tool accepts a typed `request` and a
`credential`:

```json
{
  "request": {
    "vendor_id": "00000000-0000-4000-8000-000000000010"
  },
  "credential": {
    "bearer_token": "transport-verified-token"
  }
}
```

Input models set `extra="forbid"`; unknown fields and bad UUID/range/date shapes return
`INVALID_ARGUMENT`. The bearer field is marked write-only in tool JSON Schema and Pydantic does not
serialize its plaintext value.

### Success envelope

```json
{
  "success": true,
  "data": {"status": "healthy"},
  "error": null,
  "meta": {
    "correlation_id": "d6ad03fd-3836-4f18-8f03-b247dbcd013a",
    "served_at": "2026-07-21T12:00:00Z",
    "duplicate": false,
    "warnings": []
  }
}
```

### Failure envelope

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "DEPENDENCY_UNAVAILABLE",
    "message": "document_store is temporarily unavailable",
    "retryable": true,
    "details": {"dependency": "document_store", "partial_result": "document_registered"},
    "correlation_id": "aa203975-f71a-4e8e-b7d7-a2be69cdf1ac"
  },
  "meta": {
    "correlation_id": "aa203975-f71a-4e8e-b7d7-a2be69cdf1ac",
    "served_at": "2026-07-21T12:00:00Z",
    "duplicate": false,
    "warnings": []
  }
}
```

The supported error codes are `INVALID_ARGUMENT`, `UNAUTHORIZED`, `FORBIDDEN`,
`RESOURCE_NOT_FOUND`, `CONFLICT`, `RATE_LIMITED`, `TIMEOUT`, `DEPENDENCY_UNAVAILABLE`,
`MALFORMED_DOCUMENT`, `LOW_CONFIDENCE_EXTRACTION`, and `INTERNAL_ERROR`. Retry only when
`retryable=true`; preserve `correlation_id` in logs. An error can name a safely committed
`partial_result`, so retry logic must use the same idempotency key.

## Identity and roles

The MCP role vocabulary is `requester`, `procurement_officer`, `procurement_manager`,
`finance_approver`, `director`, and `admin`.

- Read roles: every authenticated role.
- Write roles: procurement officer, procurement manager, director, admin.
- Approver roles: procurement manager, finance approver, director, admin.

The demo authenticator hashes tokens before lookup and contains only `org-demo` and an
`org-other` isolation fixture. Its tokens (`demo-requester-token`, `demo-officer-token`,
`demo-manager-token`, `demo-finance-token`, and `demo-admin-token`) are public test credentials.
Production must put each HTTP MCP service behind OAuth, verify transport identity, map claims to the
shared `Identity`, and remove `Authenticator.demo()`.

## Tool catalog

Every server also exposes `health(request: {include_dependencies?: boolean})` without a credential.

### Vendor server

| Tool | Input summary | Role | Behavior |
|---|---|---|---|
| `search_vendors` | category/location/status, limit 1–100, offset | Read | Tenant-scoped filtered page. |
| `get_vendor_profile` | vendor ID | Read | Safe vendor profile or not found. |
| `get_vendor_history` | vendor ID | Read | Historical status/activity. |
| `get_previous_orders` | vendor ID | Read | Previous-order summary. |
| `get_vendor_performance` | vendor ID | Read | Score and delivery performance. |
| `check_vendor_eligibility` | vendor ID, procurement request ID | Read | Deterministic eligibility result. |
| `update_vendor_status` | vendor ID, new status, reason | Write | Audited status transition. |

### Quotation server

| Tool | Input summary | Role | Behavior |
|---|---|---|---|
| `register_quotation` | vendor/request/document UUIDs, idempotency key | Write | Idempotent registration; rejects a duplicate document under another key. |
| `get_quotation` | quotation ID | Read | Normalized tenant-scoped record. |
| `extract_quotation_fields` | quotation ID | Read | Extraction with explicit dependency/partial failure. |
| `get_quotation_evidence` | quotation ID, snake_case field name | Read | Value plus page, text, bounding box, confidence, source. |
| `compare_quotations` | 2–20 quotation IDs | Read | Normalized comparison for one tenant. |
| `validate_quotation_totals` | quotation ID | Read | Verifies subtotal, tax, shipping, discount, and total arithmetic. |
| `flag_missing_fields` | quotation ID | Read | Lists absent required fields without inventing defaults. |

### Policy server

| Tool | Input summary | Role | Behavior |
|---|---|---|---|
| `get_procurement_policy` | category, organization ID, effective date | Read | Versioned effective policy; organization must match identity. |
| `check_budget_authority` | user ID, positive amount, ISO currency | Read | Authority decision and required escalation. |
| `get_required_approvers` | amount, currency, category | Read | Required approver roles. |
| `check_mandatory_policy_rules` | procurement request ID | Read | Mandatory rule pass/fail. |
| `get_scoring_policy` | category | Read | Five-dimension scoring weights. |

### Procurement server

| Tool | Input summary | Role | Behavior |
|---|---|---|---|
| `create_procurement_request` | title, description, category, quantity, budget/currency, future deadline, idempotency key | Any authenticated | Lets requester identities create their own tenant record. |
| `get_procurement_request` | request ID | Read | Request and workflow state. |
| `save_vendor_evaluation` | request/vendor IDs, evaluation object, idempotency key | Write | State-checked idempotent evaluation write. |
| `submit_for_approval` | request/vendor IDs, rationale, confidence, idempotency key | Write | Persists recommendation and moves to approval. |
| `create_purchase_order_draft` | request/vendor IDs, idempotency key | Approver | Requires approved state; creates only a draft. |
| `get_workflow_status` | request ID | Read | Current state and timeline. |

### Communication server

| Tool | Input summary | Role | Behavior |
|---|---|---|---|
| `create_clarification_draft` | vendor ID, 1–20 questions, idempotency key | Write | Creates an internal draft. |
| `send_clarification_request` | draft ID, `human_approved`, idempotency key | Approver | Rejects false approval; writes only to mock inbox; rate limited. |
| `get_vendor_responses` | vendor ID, request ID | Read | Reads tenant-scoped mock responses. |
| `attach_response_to_request` | response/request IDs, idempotency key | Write | Idempotently attaches a response. |

## Idempotency, timeouts, and auditing

Write calls scope an idempotency record to organization, operation, and key. The runtime hashes
canonical input. Repeating the same key and payload returns the stored result with duplicate state;
changing the payload returns `CONFLICT`. The demo ledger is concurrency-safe but process-local.

Each tool invocation has a default three-second deadline. Timeout maps to a retryable `TIMEOUT`.
Expected domain failures retain a safe message; unexpected exceptions log server-side and return a
generic non-retryable `INTERNAL_ERROR`. Successful tool calls log service, operation, subject, and
correlation ID without bearer secrets.

Communication additionally uses a sliding-window limiter (five sends per minute by default). This
is process-local; a production deployment needs a shared limiter at the gateway or in Redis.

## Production adapter checklist

1. Replace demo authentication with MCP OAuth and mapped tenant/role claims.
2. Replace in-memory stores and idempotency ledger with transactional organization-scoped adapters.
3. Put services on private networking and set exact allowed hosts/origins.
4. Store secrets only in the managed secret store; never send them in tool data.
5. Add distributed rate limiting and durable audit export.
6. Preserve the envelope and error codes so workflow retry rules remain stable.
7. Keep communication approval-gated and use an outbox if a real delivery provider is added.
8. Load-test timeouts and add service health alerts before enabling managed HTTP transport.

See `mcp-servers/OPERATIONS.md` for process commands and the test suite
`apps/api/tests/test_mcp_contracts.py` for executable contract examples.
