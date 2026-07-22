# Procurement workflow

The workflow is deterministic where a rule can decide, bounded where asynchronous work can fail,
and interruptible where a human must supply context or authority. `app/workflow/graph.py` compiles an
executable LangGraph `StateGraph`. The API's SQL service receives already normalized
requirements/quotations, condenses those pure preprocessing nodes, and executes the durable
evaluation/conflict/ranking/approval transitions one at a time so it can persist state and audit
atomically. Complete state is stored as JSON after every durable node, so a worker restart does not
require recomputing prior decisions.

## State machine

```mermaid
flowchart TD
    Start([POST workflow with idempotency key]) --> Init[initialize\nnormalize request]
    Init --> ExtractReq[extract_requirements]
    ExtractReq --> ValidateReq[validate_requirements]
    ValidateReq --> Context[load_vendor_context]
    Context -->|no vendors| Failed([fail_safely])
    Context --> ExtractQuote[extract_quotation]
    ExtractQuote --> Verify[verify_extracted_fields]
    Verify --> Fanout[evaluate_vendor_subgraphs\nbounded parallel fan-out]
    Fanout --> Conflicts[detect_conflicts\nmissing + repeated/disputed evidence]
    Conflicts -->|questions, attempt < 2| ClarifyGate[clarification_required\nawait manager decision]
    ClarifyGate -->|reject| Insufficient[retain unresolved evidence]
    ClarifyGate -->|approve| Inbox[mock vendor inbox]
    Inbox -->|response| Apply[attach confirmed value\ncheckpoint + audit]
    Apply --> Conflicts
    Conflicts -->|no new questions| Score[calculate_scores]
    Insufficient --> Score
    Score --> Rank[rank_vendors\nmandatory eligibility + stable tie-break]
    Rank --> Recommend[recommendation\nor insufficient_evidence]
    Recommend -->|fully bound action| ApprovalWait[awaiting_approval]
    Recommend -->|insufficient evidence| Manual([completed · manual review required])
    ApprovalWait -->|reject + reason| Rejected([rejected])
    ApprovalWait -->|edit| Rebind[recalculate against eligible ranking\nissue new one-use token]
    Rebind --> ApprovalWait
    ApprovalWait -->|approve valid token + unchanged request| Draft[create PO draft\nexecuted = false]
    Draft --> Approved([approved])

    Fanout -. vendor timeout/failure .-> Fanout
    Init -. bad state / timeout / iteration cap .-> Failed
    Fanout -. bad state / timeout / iteration cap .-> Failed
    Conflicts -. bad state / timeout / iteration cap .-> Failed
    Rank -. bad state / timeout / iteration cap .-> Failed
```

Cancellation is available for the initiator or a manager/director/admin while the workflow is
non-terminal. Approved, rejected, completed, failed, and cancelled runs cannot be resumed.

## Start contract

`POST /api/v1/procurement-requests/{request_id}/workflows` accepts:

- a required idempotency key;
- the complete set of 1–25 eligible quotation IDs currently projected for the tenant request;
- the unique vendor IDs bound to those quotations;
- `max_iterations` from 1–20 (default 8); and
- `concurrency_limit` from 1–10 (default 4).

The browser cannot submit scores, requirements, evidence, financial values, vendor history, or
mandatory outcomes. The service tenant-scopes every identifier, requires the complete eligible set
to prevent quotation cherry-picking, chooses the newest quotation per vendor, and reconstructs all
evaluation facts from persisted request, vendor, quotation, requirement, and extracted-field rows.
The key is unique inside an organization. Reusing it with the same request and identifier sets
returns the original run; changing the request or identifiers returns `409`. A second distinct run
is rejected while the current workflow is non-terminal. The request pointer and status are updated
in the same SQL transaction as the initial checkpoint and audit event.

## Typed state

`ProcurementGraphState` contains identity and request keys, normalized request, requirements,
vendor/quotation inputs, per-vendor evaluation results, missing information, conflicts,
clarifications, ranking, recommendation, approval state, errors/warnings, tool/token counters,
timestamps, the current node, status, schema version, and iteration cap. It is deliberately
JSON-safe; persisted state is validated before every resume.

Canonical JSON uses sorted keys and compact separators. Every checkpoint stores its SHA-256 hash.
On load, the service compares the stored hash, state version, workflow identity, organization, and
request identity. A mismatch fails the run closed with `corrupted_checkpoint` instead of continuing
from potentially manipulated state.

## Vendor evaluation and ranking

Each vendor evaluation is wrapped in a semaphore and a 15-second task timeout. `asyncio.gather`
keeps results ordered by input while converting a single vendor failure into a structured error.
Invalid vendor data is non-retryable; a timeout is retryable. The orchestration node itself has a
30-second default timeout.

The score dimensions and default weights are:

| Dimension | Default |
|---|---:|
| Technical | 30% |
| Commercial | 30% |
| Delivery | 15% |
| Risk | 10% |
| Compliance | 15% |

Custom weights must contain exactly those five dimensions, each within 0–100, and total exactly
100. Any mandatory failure or unavailable exchange rate disqualifies the vendor and forces its
final score to zero. Eligible vendors sort by final score descending, technical score descending,
commercial score descending, case-folded vendor name, then vendor ID. This stable tie-break sequence
makes repeated runs reproducible.

The recommendation can be `recommend_vendor` only when the winner has supporting evidence, exact
quotation/amount/currency binding, and no unresolved missing/disputed fields. Otherwise it becomes
`insufficient_evidence` with low confidence, completes without an approval action, and records a
manual-review warning. Unresolved quotation conflicts override an otherwise valid recommendation
and remain in state for human review.

## Clarification loop

The conflict detector compares repeated values across documents and carries explicitly disputed
fields forward. Missing fields and conflicts generate one question per `(vendor, field)`, with no
duplicate question. At most two attempts are generated.

Questions begin in `awaiting_approval`. Only manager, director, or admin users may approve their
send. Approval moves the item to the tenant-scoped mock inbox; rejection leaves it unresolved. A
response removes that field from missing/disputed sets, optionally stores a confirmed value, removes
the associated conflict, records an audit event, and resumes only after all pending items answer.
Expired or already-decided requests return `409`.

There is no real email provider in the reference implementation. This prevents a demo, test, or
hostile quotation from messaging a real vendor.

## Approval boundary

The workflow first produces a recommendation; it cannot approve itself. An approval request:

1. verifies the workflow is awaiting approval and has a fully bound recommendation;
2. rebuilds vendor, quotation, amount, currency, score, description, and quantity from the persisted
   eligible rank instead of trusting caller financial fields;
3. rechecks quotation tenant/request/vendor ownership plus its current total and currency;
4. optionally validates that the assigned approver is active and has manager/director/admin role;
5. stores canonical action and request hashes, then issues a random token whose SHA-256 digest and
   expiration are the only challenge material persisted; and
6. appends `approval_requested` to the audit chain.

Only manager, director, and admin roles can decide. The service checks assignment, status,
expiration, constant-time token digest, payload hash, request fingerprint, and current workflow
status. A consumed token cannot replay. A changed request makes the approval stale. Rejection
requires a reason. An edit must select a currently eligible ranked vendor and creates a replacement
approval/token; it never silently mutates the old decision.

Approval may create a `PurchaseOrderDraft`, but the row explicitly starts with `executed=false`.
This is an internal artifact, not an order submission or financial commitment.

## Checkpoints, audit, and streaming

Each successful node increments `state_version`, writes a checkpoint, writes a
`workflow_node_completed` event with duration, and commits. Failures and cancellation also write a
final checkpoint and event. Audit events use:

```text
event_hash = SHA-256(canonical event material including previous_hash)
```

The first event points to 64 zeros. Verification recalculates every link and returns
`integrity_verified` through the audit API. This is tamper-evident rather than externally signed or
WORM storage; see [Security](security.md).

`GET /api/v1/workflows/{workflow_id}/events` emits Server-Sent Events. With `follow=false`, it sends
the current history and closes. With `follow=true`, it polls for up to 1–300 seconds (default 30),
emits `workflow` events, and sends keepalives while idle. Clients should reconnect and reconcile
with the workflow GET endpoint rather than treating SSE as the source of truth.

## Recovery and troubleshooting

| Symptom | Meaning and action |
|---|---|
| `409` on workflow start | The idempotency key belongs to another request, or lifecycle state conflicts. Generate a new key only for a genuinely new command. |
| `409` on resume | A clarification is still pending or the run is terminal. Resolve the pending item or start a new workflow. |
| `iteration_limit_exceeded` | The run exhausted its configured bound. Inspect conflicts/audit before starting a corrected run. |
| `node_timeout` | A node exceeded its deadline. Inspect the failing node and dependency health; resume only from a verified checkpoint. |
| `node_failed` | Deterministic input/state validation failed. The safe message and current node are persisted. |
| Audit `integrity_verified=false` | Treat the workflow history as compromised; stop approvals, preserve the database, and investigate. |
| Approval stale/consumed | The request changed, token expired, or token was already used. Recompute and issue a fresh approval. |

The compiled `StateGraph` is the portable full topology used by workers, evaluation, and topology
tests. `ProcurementWorkflowService` owns the production-style SQL checkpoint/audit transaction
boundary and uses a condensed topology after API-side normalization. It does not delegate
persistence to a LangGraph checkpointer, so the full and durable representations are intentionally
tested together.
