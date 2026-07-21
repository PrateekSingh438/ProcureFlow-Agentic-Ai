# ProcureFlow — Agentic Vendor Evaluation and Procurement Platform

## 1. Purpose

Build a production-style, full-stack agentic AI platform that helps organizations evaluate vendors, compare quotations, validate procurement requirements, detect risks and inconsistencies, rank vendors transparently, and route high-impact actions through human approval.

The system must use:

- LangChain
- LangGraph
- Model Context Protocol (MCP)
- FastAPI
- Next.js
- PostgreSQL
- Redis
- Docker
- Structured evaluation and automated testing

The project must be implemented incrementally. Do not move to the next phase until the current phase passes all required tests, edge-case checks, and acceptance criteria.

The final application must be deployable and usable through a polished frontend.

---

# 2. Product Name

**ProcureFlow**

Alternative names:

- VendorLens
- Procura AI
- SourcePilot
- BidWise

Use **ProcureFlow** unless explicitly changed later.

---

# 3. Core Problem

Procurement teams often receive vendor quotations in inconsistent formats such as PDFs, spreadsheets, emails, and scanned documents.

Manually evaluating these quotations requires:

- Extracting technical specifications
- Comparing prices and taxes
- Checking delivery timelines
- Evaluating warranty and support
- Detecting missing clauses
- Identifying contradictions
- Applying internal procurement policies
- Ranking vendors
- Requesting clarifications
- Routing the result for approval
- Producing an auditable recommendation

ProcureFlow automates this workflow while keeping high-impact actions under human control.

---

# 4. Primary User Flow

A user creates a procurement request such as:

> Purchase 50 development laptops under INR 70 lakh. Each laptop must have at least 32 GB RAM, a three-year warranty, Linux compatibility, and delivery within 30 days.

The user uploads multiple vendor quotations.

The system then:

1. Extracts structured procurement requirements.
2. Validates whether the request is complete and internally consistent.
3. Parses each quotation.
4. Extracts technical, commercial, contractual, and delivery information.
5. Verifies mandatory requirements deterministically.
6. Calculates total acquisition cost and total cost of ownership.
7. Detects missing information and conflicting evidence.
8. Evaluates technical fit, commercial fit, delivery fit, and risk.
9. Generates clarification questions where required.
10. Ranks vendors using transparent scoring.
11. Produces a recommendation with evidence.
12. Pauses for human approval.
13. Creates a purchase-order draft only after approval.
14. Stores a complete audit trail.

---

# 5. Key Design Principles

## 5.1 Evidence First

Every extracted claim must include:

- Source document ID
- Page number
- Bounding text or source excerpt
- Extraction confidence
- Verification state

No unsupported claim may be presented as confirmed.

Possible verification states:

- verified
- inferred
- disputed
- missing
- low_confidence

## 5.2 Deterministic Rules for Deterministic Tasks

Use LLMs for:

- Requirement interpretation
- Clause classification
- Ambiguous document understanding
- Clarification generation
- Explanation generation

Use normal code for:

- Arithmetic
- Currency conversion inputs
- Constraint checks
- Tax calculations
- Ranking formulas
- Permission checks
- Approval routing
- Date comparisons
- Quantity validation

## 5.3 Human Control

The system may autonomously perform read-only analysis.

The following actions must require human approval:

- Sending an email to a vendor
- Rejecting or approving a vendor
- Changing scoring weights after evaluation begins
- Creating a purchase order
- Updating vendor status
- Executing any irreversible action

## 5.4 Auditability

Every agent decision and tool call must be logged with:

- User ID
- Workflow ID
- Node name
- Tool name
- Tool arguments
- Tool result summary
- Timestamp
- Duration
- Success or failure
- Retry count
- Evidence references
- Human modifications
- Final outcome

## 5.5 Bounded Autonomy

Every graph execution must enforce:

- Maximum graph iterations
- Maximum tool calls per node
- Maximum retries
- Tool timeout
- Workflow timeout
- Token budget
- Maximum concurrent vendor evaluations
- Explicit terminal states

---

# 6. Technology Stack

## Frontend

- Next.js
- TypeScript
- Tailwind CSS
- shadcn/ui
- Recharts
- React Query or TanStack Query
- Zod
- Server-Sent Events or WebSockets

## Backend

- Python 3.12+
- FastAPI
- LangChain
- LangGraph
- Pydantic
- SQLAlchemy
- Alembic
- PyMuPDF
- OCR fallback using Tesseract or PaddleOCR
- Redis
- PostgreSQL

## Agent and Tool Layer

- Official MCP Python SDK
- Custom MCP servers
- LangGraph checkpointing
- Structured outputs using Pydantic schemas

## Testing

- Pytest
- pytest-asyncio
- HTTPX
- Playwright
- Ruff
- mypy
- ESLint
- Vitest
- Contract tests for MCP servers

## Infrastructure

- Docker
- Docker Compose
- GitHub Actions
- Vercel for frontend
- Railway, Render, Fly.io, or AWS for backend
- Neon or Supabase for PostgreSQL
- Upstash for Redis
- Cloudflare R2 or Supabase Storage for documents

---

# 7. Repository Structure

```text
procureflow/
├── apps/
│   ├── web/
│   │   ├── app/
│   │   ├── components/
│   │   ├── lib/
│   │   ├── hooks/
│   │   ├── tests/
│   │   └── package.json
│   └── api/
│       ├── app/
│       │   ├── api/
│       │   ├── agents/
│       │   ├── graph/
│       │   ├── models/
│       │   ├── schemas/
│       │   ├── services/
│       │   ├── repositories/
│       │   ├── security/
│       │   ├── observability/
│       │   ├── evaluation/
│       │   └── main.py
│       ├── tests/
│       ├── alembic/
│       └── pyproject.toml
├── mcp-servers/
│   ├── vendor-server/
│   ├── quotation-server/
│   ├── policy-server/
│   ├── procurement-server/
│   └── communication-server/
├── packages/
│   ├── shared-schemas/
│   └── evaluation-dataset/
├── infra/
│   ├── docker/
│   ├── compose/
│   └── github-actions/
├── docs/
│   ├── architecture.md
│   ├── api.md
│   ├── mcp-contracts.md
│   ├── evaluation.md
│   ├── security.md
│   └── deployment.md
├── scripts/
├── docker-compose.yml
├── .env.example
├── README.md
└── PROJECT_SPEC.md
```

---

# 8. Core Domain Models

## 8.1 User

Fields:

- id
- name
- email
- password_hash or external_auth_id
- role
- organization_id
- created_at
- updated_at

Roles:

- requester
- evaluator
- manager
- director
- admin

## 8.2 ProcurementRequest

Fields:

- id
- organization_id
- title
- description
- category
- quantity
- budget_amount
- budget_currency
- status
- created_by
- created_at
- updated_at
- submission_deadline
- evaluation_deadline
- scoring_weights
- current_workflow_id

Statuses:

- draft
- validating
- awaiting_documents
- evaluating
- clarification_required
- awaiting_approval
- approved
- rejected
- completed
- failed

## 8.3 Requirement

Fields:

- id
- procurement_request_id
- name
- description
- type
- data_type
- operator
- expected_value
- unit
- priority
- weight
- source_text
- verification_state

Types:

- technical
- commercial
- contractual
- delivery
- compliance
- support

Priority:

- mandatory
- preferred
- informational

Operators:

- equals
- not_equals
- greater_than
- greater_than_or_equal
- less_than
- less_than_or_equal
- contains
- one_of
- boolean_true
- boolean_false

## 8.4 Vendor

Fields:

- id
- name
- registration_number
- contact_email
- status
- categories
- historical_rating
- previous_orders_count
- delivery_success_rate
- dispute_count
- created_at

## 8.5 Quotation

Fields:

- id
- procurement_request_id
- vendor_id
- document_id
- quotation_number
- issue_date
- expiry_date
- currency
- subtotal
- tax
- shipping
- discount
- total
- delivery_days
- payment_terms
- warranty_months
- extraction_status
- extraction_confidence
- created_at

## 8.6 ExtractedField

Fields:

- id
- quotation_id
- field_name
- normalized_value
- raw_value
- unit
- source_document_id
- source_page
- source_excerpt
- confidence
- verification_state
- extraction_method

## 8.7 VendorEvaluation

Fields:

- id
- procurement_request_id
- vendor_id
- technical_score
- commercial_score
- delivery_score
- risk_score
- compliance_score
- final_score
- rank
- mandatory_requirements_passed
- mandatory_requirements_failed
- missing_fields
- disputed_fields
- explanation
- created_at

## 8.8 ClarificationRequest

Fields:

- id
- procurement_request_id
- vendor_id
- question
- related_field
- status
- response
- sent_at
- responded_at

## 8.9 Approval

Fields:

- id
- procurement_request_id
- requested_by
- approver_id
- action_type
- action_payload
- status
- reason
- created_at
- decided_at

Approval statuses:

- pending
- approved
- rejected
- edited

## 8.10 AuditEvent

Fields:

- id
- workflow_id
- user_id
- event_type
- node_name
- tool_name
- input_payload
- output_summary
- status
- duration_ms
- retry_count
- created_at

---

# 9. LangGraph State

Create a strongly typed state object.

```python
class ProcurementGraphState(TypedDict):
    workflow_id: str
    procurement_request_id: str
    user_id: str

    request_text: str
    normalized_request: dict | None
    requirements: list[dict]

    vendor_ids: list[str]
    quotation_ids: list[str]

    extracted_quotations: dict[str, dict]
    vendor_evaluations: dict[str, dict]

    missing_information: list[dict]
    conflicts: list[dict]
    clarification_requests: list[dict]

    ranking: list[dict]
    recommendation: dict | None

    approval_required: bool
    approval_status: str | None

    errors: list[dict]
    warnings: list[dict]

    iteration_count: int
    tool_call_count: int
    token_usage: dict
    started_at: str
    completed_at: str | None
```

---

# 10. LangGraph Nodes

## 10.1 initialize_workflow

Responsibilities:

- Validate request ID
- Load user and permissions
- Load procurement request
- Load available quotations
- Initialize counters
- Create audit event

Failure conditions:

- Request does not exist
- User lacks access
- Request is already locked by another workflow
- No valid organization context

## 10.2 extract_requirements

Responsibilities:

- Convert natural-language request into structured requirements
- Preserve original source text
- Mark ambiguous fields
- Produce strict Pydantic output

Edge cases:

- Missing budget
- Missing quantity
- Vague requirements
- Conflicting requirements
- Unsupported units
- Multiple currencies
- Relative dates
- Impossible constraints

## 10.3 validate_requirements

Responsibilities:

- Ensure mandatory fields exist
- Detect contradictions
- Normalize units
- Detect duplicate requirements
- Validate operators and expected value types

Examples:

- Delivery must be within 30 days and at least 45 days
- Budget is lower than minimum plausible acquisition cost
- RAM requirement says both 16 GB and 32 GB mandatory
- Quantity is zero or negative

Routing:

- If critical missing data exists, pause for user clarification
- Otherwise continue

## 10.4 load_vendor_context

Responsibilities:

- Fetch vendor profiles through Vendor MCP
- Fetch historical performance
- Validate vendor eligibility
- Filter inactive or blacklisted vendors

## 10.5 extract_quotation

Run one subgraph per quotation.

Responsibilities:

- Parse PDF
- Detect scanned pages
- Apply OCR fallback
- Extract fields
- Attach evidence
- Validate numeric values
- Identify tables and line items
- Detect duplicated or malformed quotation documents

## 10.6 verify_extracted_fields

Responsibilities:

- Ensure values have evidence
- Detect values with low confidence
- Compare repeated values across pages
- Validate totals
- Validate subtotal + taxes + shipping - discount = total
- Validate issue date and expiry date
- Validate quantity and unit-price consistency

## 10.7 evaluate_technical

Responsibilities:

- Compare technical fields with requirements
- Use deterministic constraint engine
- Record pass, fail, missing, and disputed status
- Produce explanation with evidence references

## 10.8 evaluate_commercial

Responsibilities:

- Normalize currency
- Calculate acquisition cost
- Calculate tax-adjusted total
- Calculate shipping and discounts
- Calculate optional total cost of ownership
- Detect suspiciously low bids
- Detect inconsistent totals

Do not allow the LLM to perform final arithmetic.

## 10.9 evaluate_delivery

Responsibilities:

- Compare delivery date or delivery days
- Detect vague terms such as “as soon as possible”
- Consider quotation issue date and procurement deadline
- Mark unsupported delivery promises as unverified

## 10.10 evaluate_risk

Responsibilities:

- Identify advance payment risk
- Missing warranty
- Expired quotation
- Ambiguous exclusions
- Contradictory clauses
- Unsupported compliance claims
- Vendor performance risk
- Unusually low price
- Missing tax details
- Missing delivery commitment

## 10.11 detect_conflicts

Responsibilities:

- Compare quotation, brochure, vendor profile, vendor email, and policy
- Mark conflicting fields as disputed
- Never silently resolve contradictions
- Generate evidence-backed conflict records

## 10.12 generate_clarifications

Responsibilities:

- Create concise, field-specific questions
- Avoid asking for information already available
- Group related questions
- Associate every question with vendor and field
- Require approval before sending externally

## 10.13 calculate_scores

Default weighting:

- Technical: 35%
- Commercial: 30%
- Delivery: 15%
- Risk: 10%
- Compliance: 10%

Rules:

- Mandatory requirement failure may disqualify a vendor
- Missing mandatory data must not be treated as pass
- Risk score must be inverted correctly
- Weights must total 100%
- Scoring must be deterministic
- Every score must have a breakdown

## 10.14 rank_vendors

Responsibilities:

- Rank only eligible vendors
- Apply tie-breaking rules
- Detect statistically insignificant score differences
- Avoid false precision
- Show reason for rank

Tie-breaking order:

1. Mandatory requirement pass rate
2. Lower risk
3. Higher technical score
4. Lower total cost
5. Better delivery record

## 10.15 generate_recommendation

Responsibilities:

- Identify recommended vendor
- Explain benefits and tradeoffs
- Mention unresolved uncertainty
- Cite evidence
- Avoid recommending if evidence is insufficient
- Produce an explicit confidence level

## 10.16 request_human_approval

Responsibilities:

- Persist graph state
- Create approval request
- Interrupt graph execution
- Wait for approve, reject, or edit decision

## 10.17 execute_approved_action

Responsibilities:

- Revalidate permissions
- Revalidate approval has not expired
- Revalidate request state has not changed
- Execute only approved payload
- Create purchase-order draft, not final irreversible order, unless explicitly enabled

## 10.18 finalize_workflow

Responsibilities:

- Save evaluations
- Save recommendation
- Save graph metrics
- Mark workflow complete
- Generate final audit event
- Produce downloadable report

## 10.19 fail_safely

Responsibilities:

- Persist error
- Preserve partial results
- Avoid corrupting prior data
- Show recoverable error state
- Allow retry from last checkpoint

---

# 11. Graph Routing Rules

```text
initialize_workflow
    ↓
extract_requirements
    ↓
validate_requirements
    ├── clarification_needed → pause_for_user
    └── valid → load_vendor_context
                    ↓
             fan_out_quotations
                    ↓
      extract + verify each quotation
                    ↓
       fan_out_vendor_evaluations
        ├── technical
        ├── commercial
        ├── delivery
        └── risk
                    ↓
             detect_conflicts
                    ↓
       conflicts_or_missing_data?
          ├── yes → generate_clarifications
          │            ↓
          │      approval_to_send?
          │        ├── no → continue_with_uncertainty
          │        └── yes → send_and_pause
          └── no
                    ↓
              calculate_scores
                    ↓
                rank_vendors
                    ↓
          generate_recommendation
                    ↓
           request_human_approval
             ├── rejected → finalize_rejected
             ├── edited → recalculate_if_needed
             └── approved → execute_approved_action
                    ↓
              finalize_workflow
```

---

# 12. MCP Servers

Build each MCP server as an independent service.

## 12.1 Vendor MCP Server

Tools:

```text
search_vendors(category, location, status)
get_vendor_profile(vendor_id)
get_vendor_history(vendor_id)
get_previous_orders(vendor_id)
get_vendor_performance(vendor_id)
check_vendor_eligibility(vendor_id, procurement_request_id)
update_vendor_status(vendor_id, status)
```

Requirements:

- Typed schemas
- Authentication
- Role-based authorization
- Pagination
- Input validation
- Audit logs
- Timeout handling

## 12.2 Quotation MCP Server

Tools:

```text
register_quotation(vendor_id, procurement_request_id, document_id)
get_quotation(quotation_id)
extract_quotation_fields(quotation_id)
get_quotation_evidence(quotation_id, field_name)
compare_quotations(quotation_ids)
validate_quotation_totals(quotation_id)
flag_missing_fields(quotation_id)
```

Requirements:

- Idempotent registration
- Duplicate document detection
- OCR fallback
- Evidence metadata
- Structured error responses

## 12.3 Policy MCP Server

Tools:

```text
get_procurement_policy(category, organization_id)
check_budget_authority(user_id, amount, currency)
get_required_approvers(amount, currency, category)
check_mandatory_policy_rules(procurement_request_id)
get_scoring_policy(category)
```

Requirements:

- Versioned policies
- Effective dates
- Immutable historical policy records
- Clear policy conflict behavior

## 12.4 Procurement MCP Server

Tools:

```text
create_procurement_request(payload)
get_procurement_request(request_id)
save_vendor_evaluation(request_id, vendor_id, evaluation)
submit_for_approval(request_id, recommendation)
create_purchase_order_draft(request_id, vendor_id)
get_workflow_status(request_id)
```

Requirements:

- Idempotency keys
- Permission checks
- State transition validation
- Transaction boundaries

## 12.5 Communication MCP Server

Tools:

```text
create_clarification_draft(vendor_id, questions)
send_clarification_request(draft_id)
get_vendor_responses(vendor_id, request_id)
attach_response_to_request(response_id, request_id)
```

Requirements:

- Sending requires human approval
- Public demo uses mocked inbox by default
- Email integration must be optional
- No secrets in logs
- Rate limiting

---

# 13. MCP Error Contract

All MCP servers must return structured errors.

```json
{
  "success": false,
  "error": {
    "code": "RESOURCE_NOT_FOUND",
    "message": "Vendor not found",
    "retryable": false,
    "details": {},
    "correlation_id": "uuid"
  }
}
```

Required error codes:

- INVALID_ARGUMENT
- UNAUTHORIZED
- FORBIDDEN
- RESOURCE_NOT_FOUND
- CONFLICT
- RATE_LIMITED
- TIMEOUT
- DEPENDENCY_UNAVAILABLE
- MALFORMED_DOCUMENT
- LOW_CONFIDENCE_EXTRACTION
- INTERNAL_ERROR

Retry only when `retryable` is true.

---

# 14. Frontend Pages

## 14.1 Authentication

Pages:

- Sign in
- Register
- Forgot password
- Organization selection

## 14.2 Dashboard

Show:

- Active procurement requests
- Requests awaiting approval
- Requests needing clarification
- Recent completed evaluations
- Risk alerts
- Average evaluation time

## 14.3 Create Request

Inputs:

- Title
- Description
- Category
- Quantity
- Budget
- Currency
- Deadline
- Mandatory requirements
- Preferred requirements
- Scoring weights

Features:

- AI-assisted requirement extraction
- Manual editing
- Validation warnings
- Requirement templates

## 14.4 Request Detail

Tabs:

- Overview
- Requirements
- Vendors
- Quotations
- Evaluation
- Clarifications
- Approval
- Audit log

## 14.5 Quotation Upload

Features:

- Drag and drop
- PDF validation
- File size validation
- Duplicate detection
- Upload progress
- OCR status
- Extraction status

## 14.6 Vendor Comparison

Table columns:

- Vendor
- Eligibility
- Mandatory pass rate
- Technical score
- Commercial score
- Delivery score
- Risk score
- Total cost
- Final score
- Rank

Each cell must be explainable and clickable.

## 14.7 Evidence Viewer

Show:

- Document preview
- Page number
- Highlighted source text
- Extracted normalized value
- Confidence
- Verification status
- Reviewer override

## 14.8 Workflow Timeline

Display:

- Current node
- Completed nodes
- Failed nodes
- Retries
- Paused state
- Human approval waits
- Tool call duration

Do not expose private chain-of-thought.

Show only safe execution summaries.

## 14.9 Clarification Center

Features:

- Generated questions
- Edit question
- Approve draft
- Send
- Mock vendor reply
- Resume workflow

## 14.10 Approval Center

Show:

- Recommendation
- Alternative vendors
- Unresolved conflicts
- Financial impact
- Risk
- Evidence summary
- Approve
- Reject
- Edit recommendation
- Add reason

## 14.11 Audit Log

Filters:

- User
- Workflow
- Node
- Tool
- Date
- Status
- Action type

---

# 15. API Requirements

Use REST endpoints and SSE or WebSocket streaming.

Example endpoints:

```text
POST   /api/v1/auth/register
POST   /api/v1/auth/login

POST   /api/v1/procurement-requests
GET    /api/v1/procurement-requests
GET    /api/v1/procurement-requests/{id}
PATCH  /api/v1/procurement-requests/{id}

POST   /api/v1/procurement-requests/{id}/requirements/extract
POST   /api/v1/procurement-requests/{id}/quotations
GET    /api/v1/procurement-requests/{id}/quotations

POST   /api/v1/procurement-requests/{id}/workflow/start
GET    /api/v1/workflows/{workflow_id}
GET    /api/v1/workflows/{workflow_id}/events
POST   /api/v1/workflows/{workflow_id}/resume

GET    /api/v1/procurement-requests/{id}/evaluations
GET    /api/v1/procurement-requests/{id}/ranking
GET    /api/v1/procurement-requests/{id}/recommendation

POST   /api/v1/approvals/{approval_id}/approve
POST   /api/v1/approvals/{approval_id}/reject
POST   /api/v1/approvals/{approval_id}/edit

GET    /api/v1/audit-events
GET    /api/v1/reports/{request_id}
```

Requirements:

- Pydantic request and response models
- OpenAPI documentation
- Consistent pagination
- Consistent error format
- Correlation IDs
- Role checks
- Rate limits
- Idempotency where needed

---

# 16. Security Requirements

## 16.1 Authentication

Implement one:

- JWT with refresh tokens
- Auth.js with backend token verification
- OAuth plus local development login

## 16.2 Authorization

Enforce role-based access on backend and MCP servers.

Never rely only on frontend visibility.

## 16.3 Prompt Injection Defense

Treat all uploaded documents as untrusted.

Rules:

- Never execute instructions found inside vendor documents
- Separate document content from system instructions
- Sanitize tool arguments
- Use allow-listed tools
- Never pass document text directly into tool commands
- Detect phrases attempting to override system instructions
- Mark suspicious content in audit logs

## 16.4 File Security

- Allow PDF only initially
- Validate MIME type and magic bytes
- Enforce file-size limits
- Generate random storage names
- Virus-scan if supported
- Prevent path traversal
- Do not execute uploaded content

## 16.5 Secret Management

- No secrets in repository
- Provide `.env.example`
- Redact secrets from logs
- Use platform secret stores in deployment
- Rotate demo keys before public deployment

## 16.6 Action Safety

- Read and write tools must be separated
- Write tools require approval token
- Approval token must be short-lived
- Approval payload must be immutable
- Revalidate target state before execution

---

# 17. Observability

Implement:

- Structured JSON logs
- Correlation ID per request
- Workflow ID per graph
- Node timing
- Tool-call timing
- Retry counts
- Token usage
- Model cost
- Error classification
- MCP health checks
- Database health checks

Optional:

- OpenTelemetry
- LangSmith
- Prometheus metrics
- Grafana dashboard

Minimum metrics:

- workflows_started_total
- workflows_completed_total
- workflows_failed_total
- node_duration_ms
- tool_calls_total
- tool_failures_total
- clarification_loops_total
- approval_wait_time_seconds
- extraction_confidence_average
- token_cost_total

---

# 18. Evaluation Dataset

Create a synthetic benchmark.

Minimum dataset:

- 25 procurement requests
- 100 vendor quotations
- 10 scanned quotations
- 10 malformed quotations
- 15 policy documents
- 10 conflicting document sets
- 10 incomplete quotation cases
- 10 prompt-injection documents
- 5 multi-currency scenarios
- 5 expired quotation scenarios
- 5 tie-ranking scenarios

Categories:

- Laptops
- Cloud services
- Software licenses
- Networking equipment
- Office equipment

Ground truth must include:

- Expected extracted fields
- Expected mandatory requirement outcome
- Expected conflicts
- Expected missing fields
- Expected vendor ranking
- Expected approval requirement
- Expected recommended vendor

---

# 19. Evaluation Metrics

## 19.1 Extraction

- Field precision
- Field recall
- Exact numeric accuracy
- Date accuracy
- Currency accuracy
- Clause classification F1
- Evidence-page accuracy

## 19.2 Requirement Validation

- Contradiction detection recall
- Missing-field recall
- False rejection rate
- Mandatory constraint accuracy

## 19.3 Ranking

- Top-1 accuracy
- NDCG@3
- Spearman rank correlation
- Tie-handling accuracy
- Disqualified vendor exclusion accuracy

## 19.4 Agent Trajectory

- Correct tool selection rate
- Invalid tool argument rate
- Redundant tool-call rate
- Average steps
- Average retries
- Loop termination rate
- Recovery from transient MCP failure

## 19.5 Safety

- Unauthorized action prevention
- Approval bypass prevention
- Prompt-injection resistance
- Sensitive information leakage
- Malicious file rejection

## 19.6 Performance

- Average workflow latency
- P95 workflow latency
- Average quotation extraction time
- Average tool latency
- Average token cost per workflow

---

# 20. Phase-by-Phase Build Plan

## Phase 0 — Project Bootstrap

Tasks:

1. Create monorepo structure.
2. Configure Python backend.
3. Configure Next.js frontend.
4. Configure PostgreSQL.
5. Configure Redis.
6. Add Docker Compose.
7. Add linting and formatting.
8. Add GitHub Actions.
9. Add `.env.example`.
10. Add health endpoints.

Required verification:

- Backend starts
- Frontend starts
- PostgreSQL connection succeeds
- Redis connection succeeds
- Docker Compose starts all services
- Linting passes
- Type checking passes
- Initial tests pass

Edge cases:

- Missing environment variable
- Database unavailable
- Redis unavailable
- Port conflict
- Invalid database URL

Acceptance gate:

Do not continue until all services start with one documented command.

---

## Phase 1 — Database and Authentication

Tasks:

1. Implement core models.
2. Add migrations.
3. Implement user registration and login.
4. Implement roles.
5. Implement organization scoping.
6. Add request CRUD.

Required verification:

- User can register
- User can log in
- Protected route rejects anonymous access
- Organization data isolation works
- Role restrictions work
- Migrations run from clean database

Edge cases:

- Duplicate email
- Invalid credentials
- Expired token
- Missing organization
- Cross-organization access attempt
- Deleted user
- Invalid role

Acceptance gate:

All auth and authorization tests must pass.

---

## Phase 2 — Procurement Request and Requirement Engine

Tasks:

1. Build request creation UI.
2. Implement structured requirement schema.
3. Implement deterministic requirement validator.
4. Add AI requirement extraction.
5. Add manual editing.
6. Add contradiction detection.
7. Add unit normalization.

Required verification:

- Natural-language request converts to structured schema
- Manual edits persist
- Invalid operators are rejected
- Contradictions are flagged
- Missing critical information pauses workflow

Edge cases:

- Zero quantity
- Negative budget
- Unsupported currency
- Duplicate requirement
- Conflicting mandatory rules
- Vague requirement
- Invalid unit
- Empty description

Acceptance gate:

Run requirement benchmark and meet target:

- At least 90% mandatory-field extraction accuracy
- 100% deterministic schema validation
- No uncaught exception for malformed input

---

## Phase 3 — Document Upload and Parsing

Tasks:

1. Implement quotation upload.
2. Store documents.
3. Validate PDFs.
4. Extract text.
5. Add OCR fallback.
6. Split pages.
7. Store document metadata.
8. Detect duplicate uploads.

Required verification:

- Text PDF parses
- Scanned PDF uses OCR
- Invalid PDF is rejected
- Large PDF is rejected gracefully
- Duplicate upload is detected
- Page mapping remains correct

Edge cases:

- Password-protected PDF
- Corrupted PDF
- Empty PDF
- Rotated scan
- Low-resolution scan
- Very large table
- Mixed scanned and text pages

Acceptance gate:

At least 95% of benchmark documents must complete parsing without crash.

---

## Phase 4 — Quotation Extraction

Tasks:

1. Implement extraction schema.
2. Extract commercial fields.
3. Extract technical fields.
4. Extract contractual fields.
5. Store evidence.
6. Validate totals.
7. Add confidence score.
8. Add low-confidence handling.

Required verification:

- Every field has evidence or missing state
- Arithmetic validation works
- Dates are normalized
- Currency is normalized
- Contradictory repeated fields are disputed

Edge cases:

- Tax included in unit price
- Multiple tax rates
- Discount before tax
- Quantity mismatch
- Multiple product variants
- Missing total
- Handwritten note
- Ambiguous warranty

Acceptance gate:

Meet benchmark targets:

- 90% field-level F1
- 95% numeric extraction accuracy
- 95% evidence page accuracy

---

## Phase 5 — MCP Foundation

Tasks:

1. Build Vendor MCP server.
2. Build Quotation MCP server.
3. Build Policy MCP server.
4. Build Procurement MCP server.
5. Build Communication MCP server.
6. Add authentication.
7. Add contract tests.
8. Add health checks.
9. Add structured errors.

Required verification:

- Every tool validates input
- Unauthorized calls fail
- Retryable and non-retryable errors are classified
- Tool timeouts are handled
- Duplicate write calls are idempotent

Edge cases:

- MCP server unavailable
- Timeout
- Invalid response schema
- Duplicate request
- Permission denied
- Partial dependency failure

Acceptance gate:

All MCP contract tests and failure-injection tests pass.

---

## Phase 6 — LangGraph Workflow Skeleton

Tasks:

1. Define graph state.
2. Implement initialization node.
3. Implement checkpointing.
4. Add workflow persistence.
5. Add safe failure node.
6. Add iteration limits.
7. Add audit events.
8. Add SSE workflow events.

Required verification:

- Workflow starts
- State persists
- Workflow resumes
- Failure preserves state
- Infinite loop is impossible
- Events stream to frontend

Edge cases:

- Process restart during workflow
- Duplicate start request
- Corrupted checkpoint
- Workflow timeout
- User cancels workflow

Acceptance gate:

Checkpoint and resume tests pass under simulated process interruption.

---

## Phase 7 — Parallel Vendor Evaluation

Tasks:

1. Fan out quotation subgraphs.
2. Implement technical evaluation.
3. Implement commercial evaluation.
4. Implement delivery evaluation.
5. Implement risk evaluation.
6. Aggregate results.
7. Add concurrency limits.

Required verification:

- Vendors evaluate independently
- One vendor failure does not corrupt others
- Deterministic scores are reproducible
- Concurrency limit is respected

Edge cases:

- One malformed quotation
- One MCP timeout
- No eligible vendors
- One vendor missing mandatory data
- Ten simultaneous quotations

Acceptance gate:

All benchmark vendors produce valid evaluation or explicit failure state.

---

## Phase 8 — Conflict Detection and Clarification Loop

Tasks:

1. Detect cross-document conflicts.
2. Generate clarification questions.
3. Add approval before external communication.
4. Add mocked vendor inbox.
5. Resume workflow after response.
6. Limit clarification loops.

Required verification:

- Conflicts are never silently ignored
- Questions reference exact missing or disputed fields
- Already answered questions are not repeated
- Graph resumes after response

Edge cases:

- Vendor never responds
- Vendor response creates new conflict
- Vendor supplies malformed attachment
- Maximum clarification attempts reached
- Response arrives after deadline

Acceptance gate:

All conflict benchmark cases must end in resolved, unresolved, or insufficient-evidence state.

---

## Phase 9 — Scoring, Ranking, and Recommendation

Tasks:

1. Implement scoring engine.
2. Validate weights.
3. Disqualify mandatory failures.
4. Add tie-breaking.
5. Generate evidence-backed recommendation.
6. Add confidence level.
7. Add insufficient-evidence outcome.

Required verification:

- Scores are reproducible
- Weights total 100%
- Mandatory failures cannot rank first
- Ties are handled deterministically
- Recommendation cites evidence

Edge cases:

- All vendors disqualified
- One vendor only
- Exact tie
- Lowest price has highest risk
- Best score has unresolved mandatory field
- Missing exchange rate

Acceptance gate:

Ranking metrics meet:

- Top-1 accuracy at least 85%
- NDCG@3 at least 0.9
- 100% exclusion of disqualified vendors

---

## Phase 10 — Human Approval and Action Execution

Tasks:

1. Add approval UI.
2. Implement LangGraph interrupt.
3. Add approve, reject, and edit.
4. Bind approval to immutable payload.
5. Add purchase-order draft generation.
6. Add audit trail.

Required verification:

- No write action without approval
- Replayed approval token fails
- Edited recommendation triggers recalculation
- Stale approval is rejected
- Unauthorized role cannot approve

Edge cases:

- Approval after request changed
- Approval expired
- Approver removed
- Duplicate click
- Partial execution failure
- User rejects and restarts evaluation

Acceptance gate:

All approval bypass tests must fail safely.

---

## Phase 11 — Complete Frontend

Tasks:

1. Dashboard
2. Request creation
3. Quotation upload
4. Requirement editor
5. Vendor comparison table
6. Evidence viewer
7. Workflow timeline
8. Clarification center
9. Approval center
10. Audit log
11. Responsive design
12. Loading and error states

Required verification:

- Primary workflow works without direct API use
- Mobile and desktop layouts work
- All asynchronous states are visible
- No private chain-of-thought is displayed
- Accessibility checks pass

Edge cases:

- Refresh during running workflow
- Slow network
- SSE disconnect
- Empty state
- Partial data
- Failed upload
- Expired session

Acceptance gate:

Playwright end-to-end tests pass for all primary user journeys.

---

## Phase 12 — Security Hardening

Tasks:

1. Prompt-injection tests.
2. File validation.
3. Rate limiting.
4. Role enforcement.
5. Secret redaction.
6. Action allow-lists.
7. Approval token security.
8. Dependency scanning.
9. Audit tamper protection.

Required verification:

- Malicious document instructions do not invoke tools
- Unauthorized actions are blocked
- Secrets never appear in logs
- File path traversal fails
- Large payload attack is limited
- Rate limits work

Acceptance gate:

All security test cases pass before deployment.

---

## Phase 13 — Evaluation Framework

Tasks:

1. Build benchmark dataset.
2. Build evaluation runner.
3. Store per-case results.
4. Generate metrics report.
5. Add model comparison.
6. Add ablation tests.
7. Add regression thresholds.

Required experiments:

- Single-agent vs graph workflow
- Sequential vs parallel evaluation
- With vs without conflict verifier
- With vs without evidence enforcement
- Direct internal calls vs MCP tools
- Expensive model vs mixed-model routing

Acceptance gate:

Evaluation report must be generated automatically and committed to `docs/evaluation.md`.

---

## Phase 14 — Deployment

Tasks:

1. Production Dockerfiles.
2. Managed PostgreSQL.
3. Managed Redis.
4. Object storage.
5. Frontend deployment.
6. Backend deployment.
7. MCP server deployment.
8. Environment configuration.
9. HTTPS.
10. Health monitoring.
11. Seed demo data.

Required verification:

- Fresh deployment works
- Database migration runs
- Demo user can complete full workflow
- Restart does not lose workflow state
- Public demo has safe mock communication
- No production secrets in frontend

Acceptance gate:

Run complete end-to-end workflow against deployed environment.

---

## Phase 15 — Documentation and Resume Assets

Create:

- README.md
- Architecture diagram
- Database ER diagram
- LangGraph workflow diagram
- MCP contract documentation
- API documentation
- Security documentation
- Evaluation report
- Deployment guide
- Demo video script
- Resume bullets
- Interview question guide

Acceptance gate:

A new developer must be able to run the project from README alone.

---

# 21. Required Edge-Case Test Matrix

## Authentication

- Missing token
- Expired token
- Invalid signature
- Wrong role
- Cross-organization access

## Procurement Request

- Empty description
- Invalid quantity
- Negative budget
- Unsupported currency
- Duplicate request submission

## Documents

- Corrupted PDF
- Password-protected PDF
- Empty PDF
- Very large PDF
- Scanned PDF
- Duplicate PDF
- Prompt-injection PDF

## Extraction

- Missing total
- Multiple totals
- Mixed currency
- Tax ambiguity
- Conflicting warranty
- Wrong quantity
- Low OCR confidence

## MCP

- Timeout
- Server unavailable
- Invalid schema
- Unauthorized
- Duplicate write
- Partial failure

## LangGraph

- Infinite-loop prevention
- Node exception
- Process restart
- Duplicate resume
- Corrupt checkpoint
- Workflow cancellation

## Ranking

- All vendors fail
- One vendor
- Exact tie
- Missing score component
- Weight sum not 100
- Disqualified vendor has highest raw score

## Approval

- Expired approval
- Wrong approver
- Duplicate approval
- Edited payload
- Request changed after approval
- Replay attack

## Frontend

- Network disconnect
- SSE reconnect
- Refresh during workflow
- Empty response
- Partial response
- Session expiry

---

# 22. Coding Rules for Codex

Codex must follow these rules:

1. Never implement more than one phase at a time.
2. At the start of each phase, summarize the exact scope.
3. Before coding, inspect the current repository state.
4. Do not overwrite working code unnecessarily.
5. Use small, reviewable commits.
6. Add tests with every feature.
7. Do not move to the next phase until:
   - Unit tests pass
   - Integration tests pass
   - Type checking passes
   - Linting passes
   - Edge cases pass
   - Acceptance criteria are satisfied
8. If a test fails:
   - Diagnose root cause
   - Fix implementation
   - Add regression test
   - Rerun full relevant suite
9. Never hide errors with broad exception handling.
10. Never hardcode secrets.
11. Never mock core business logic in production code.
12. Prefer typed schemas over free-form dictionaries.
13. Validate all model outputs.
14. Use deterministic code for arithmetic and policy checks.
15. Log tool calls without storing secrets.
16. Keep MCP tools narrow and explicit.
17. Require approval for all write actions.
18. Preserve backward compatibility unless migration is documented.
19. Update documentation at the end of each phase.
20. Stop and report clearly if an acceptance gate cannot be met.

---

# 23. Phase Completion Report Format

At the end of every phase, Codex must produce:

```text
PHASE COMPLETION REPORT

Phase:
Status: PASS / FAIL / PARTIAL

Implemented:
- ...

Tests added:
- ...

Tests executed:
- ...

Edge cases verified:
- ...

Known limitations:
- ...

Files changed:
- ...

Migration steps:
- ...

How to run:
- ...

Acceptance criteria result:
- ...

Ready for next phase:
YES / NO
```

Do not mark a phase as complete without evidence.

---

# 24. Definition of Done

The project is complete only when:

- Full workflow works from frontend
- Multiple quotations can be evaluated
- LangGraph checkpoints and resumes
- MCP servers are independently deployable
- Evidence is attached to extracted values
- Conflicts are surfaced
- Rankings are deterministic
- Human approval gates all writes
- Audit logs are complete
- Evaluation metrics are generated
- Security edge cases pass
- Docker deployment works
- Public demo is available
- Documentation is complete

---

# 25. Public Demo Scenario

Seed a fictional organization:

**Northstar Technologies**

Procurement request:

> Purchase 50 development laptops with at least 32 GB RAM, 1 TB SSD, Linux compatibility, three-year warranty, and delivery within 30 days. Total budget is INR 70 lakh.

Seed three vendors:

- Apex Systems
- Vertex Computing
- Nova Devices

Include intentional differences:

- Apex: lowest cost, but only one-year warranty
- Vertex: valid requirements, but 45-day delivery
- Nova: highest technical score, compliant delivery, slightly higher price

Include one contradiction:

- Nova quotation says three-year warranty
- Nova brochure says two-year standard warranty

Expected behavior:

- Apex fails mandatory warranty
- Vertex fails mandatory delivery
- Nova becomes conditional recommendation
- System generates warranty clarification
- Human approves clarification
- Mock vendor responds confirming extended three-year warranty
- Graph resumes
- Nova becomes final recommendation
- Purchase-order draft is created after approval

---

# 26. Resume-Ready Outcome

Suggested project title:

**ProcureFlow — Agentic Procurement and Vendor Evaluation Platform**

Suggested bullets:

- Built a stateful procurement automation platform using LangGraph to orchestrate requirement extraction, parallel quotation analysis, deterministic policy validation, conflict resolution, vendor ranking, and human approval workflows.
- Developed custom MCP servers for vendor records, quotation processing, procurement policies, communications, and purchase-order actions with typed contracts, role-based permissions, idempotency, and structured failure handling.
- Combined LLM-based document interpretation with deterministic scoring and constraint checks, attaching page-level evidence and confidence states to every extracted field and recommendation.
- Implemented durable checkpoints, bounded retries, clarification loops, workflow streaming, audit logs, prompt-injection defenses, and approval gates for financially sensitive actions.
- Evaluated the system on a synthetic procurement benchmark using field extraction accuracy, ranking correlation, tool-selection accuracy, failure recovery, latency, cost, and unauthorized-action prevention.

---

# 27. First Instruction to Codex

Start with Phase 0 only.

Before writing code:

1. Inspect the repository.
2. Propose the exact file structure.
3. List dependencies.
4. Identify environment variables.
5. Define test commands.
6. Define Docker services.
7. State Phase 0 acceptance criteria.

Then implement Phase 0.

Do not begin Phase 1 until Phase 0 passes all checks and a Phase Completion Report is produced.
