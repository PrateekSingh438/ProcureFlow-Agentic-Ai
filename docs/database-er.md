# Database model

SQLAlchemy models use UUID primary keys, UTC-aware timestamps, explicit enum states, foreign keys,
checks, and tenant-oriented indexes. SQLite is supported for the no-Docker developer profile;
PostgreSQL is required when `APP_ENVIRONMENT=production`.

## Entity relationship diagram

```mermaid
erDiagram
    ORGANIZATION ||--o{ USER : contains
    ORGANIZATION ||--o{ PROCUREMENT_REQUEST : owns
    ORGANIZATION ||--o{ VENDOR : catalogs
    USER ||--o{ PROCUREMENT_REQUEST : creates
    PROCUREMENT_REQUEST ||--o{ REQUIREMENT : defines
    PROCUREMENT_REQUEST ||--o{ DOCUMENT : receives
    USER ||--o{ DOCUMENT : uploads
    DOCUMENT ||--|| QUOTATION : normalizes
    VENDOR o|--o{ QUOTATION : submits
    QUOTATION ||--o{ EXTRACTED_FIELD : evidences
    PROCUREMENT_REQUEST ||--o{ VENDOR_EVALUATION : evaluates
    VENDOR ||--o{ VENDOR_EVALUATION : receives
    PROCUREMENT_REQUEST ||--o{ CLARIFICATION_REQUEST : raises
    VENDOR ||--o{ CLARIFICATION_REQUEST : answers
    PROCUREMENT_REQUEST ||--o{ WORKFLOW_RUN : executes
    USER ||--o{ WORKFLOW_RUN : starts
    WORKFLOW_RUN ||--o{ WORKFLOW_CHECKPOINT : snapshots
    WORKFLOW_RUN ||--o{ APPROVAL : requests
    PROCUREMENT_REQUEST ||--o{ APPROVAL : governs
    USER ||--o{ APPROVAL : requests
    APPROVAL ||--o| PURCHASE_ORDER_DRAFT : unlocks
    WORKFLOW_RUN ||--o{ AUDIT_EVENT : records
    USER o|--o{ AUDIT_EVENT : acts

    ORGANIZATION {
        uuid id PK
        string name
        datetime created_at
        datetime updated_at
    }
    USER {
        uuid id PK
        uuid organization_id FK
        string email UK
        string password_hash
        enum role
        boolean is_active
    }
    PROCUREMENT_REQUEST {
        uuid id PK
        uuid organization_id FK
        uuid created_by FK
        string title
        int quantity
        decimal budget_amount
        string budget_currency
        enum status
        json scoring_weights
        uuid current_workflow_id
    }
    REQUIREMENT {
        uuid id PK
        uuid procurement_request_id FK
        enum type
        enum data_type
        enum operator
        json expected_value
        string unit
        enum priority
        decimal weight
        enum verification_state
    }
    DOCUMENT {
        uuid id PK
        uuid organization_id FK
        uuid procurement_request_id FK
        uuid created_by FK
        string sha256 UK
        string storage_key UK
        enum parse_status
        enum ocr_status
        json page_text
    }
    QUOTATION {
        uuid id PK
        uuid organization_id FK
        uuid procurement_request_id FK
        uuid vendor_id FK
        uuid document_id FK
        string currency
        decimal subtotal
        decimal total
        int delivery_days
        enum extraction_status
        float extraction_confidence
    }
    EXTRACTED_FIELD {
        uuid id PK
        uuid quotation_id FK
        uuid source_document_id FK
        string field_name
        json normalized_value
        string raw_value
        int source_page
        string source_excerpt
        float confidence
        enum verification_state
        enum extraction_method
    }
    VENDOR {
        uuid id PK
        uuid organization_id FK
        string name
        string registration_number
        string contact_email
        enum status
        json categories
        float historical_rating
    }
    VENDOR_EVALUATION {
        uuid id PK
        uuid organization_id FK
        uuid procurement_request_id FK
        uuid vendor_id FK
        decimal final_score
        int rank
        boolean disqualified
        json missing_fields
        json disputed_fields
        json explanation
    }
    CLARIFICATION_REQUEST {
        uuid id PK
        uuid organization_id FK
        uuid procurement_request_id FK
        uuid vendor_id FK
        string related_field
        enum status
        int attempt_count
        uuid approved_by FK
        datetime expires_at
    }
    WORKFLOW_RUN {
        uuid id PK
        uuid organization_id FK
        uuid procurement_request_id FK
        uuid started_by FK
        enum status
        json state
        int state_version
        string idempotency_key
        boolean cancelled
    }
    WORKFLOW_CHECKPOINT {
        uuid id PK
        uuid organization_id FK
        uuid workflow_id FK
        int version
        json state
        string state_hash
        enum status
        datetime created_at
    }
    APPROVAL {
        uuid id PK
        uuid organization_id FK
        uuid procurement_request_id FK
        uuid workflow_id FK
        uuid requested_by FK
        uuid approver_id FK
        json action_payload
        string payload_hash
        string request_hash
        string approval_token_hash UK
        enum status
        datetime expires_at
    }
    PURCHASE_ORDER_DRAFT {
        uuid id PK
        uuid organization_id FK
        uuid procurement_request_id FK
        uuid approval_id FK
        string po_number UK
        json payload
        boolean executed
    }
    AUDIT_EVENT {
        uuid id PK
        uuid organization_id FK
        uuid workflow_id FK
        uuid user_id FK
        string event_type
        string node_name
        string tool_name
        json input_payload
        json output_summary
        string previous_hash
        string event_hash UK
        datetime created_at
    }
```

`current_workflow_id` on `procurement_requests` is an aggregate pointer rather than a declared
foreign key. The durable relation is `workflow_runs.procurement_request_id`; the pointer allows the
request list to resolve the active run cheaply without preventing retention of historical runs.

## Tenant isolation

`organization_id` is copied onto high-value aggregate records—documents, quotations, vendors,
evaluations, clarifications, workflows, approvals, PO drafts, and audit events—even when it could be
derived through another table. This supports fast scoped queries and defense in depth. Service
queries pair the resource identifier with the authenticated user's organization. Cross-tenant
lookups return not found.

Email is globally unique in the current schema. If the product later requires the same email in
multiple tenants, replace `uq_users_email` with a composite `(organization_id, email)` constraint
and update registration/login semantics in one migration.

## Integrity rules

- Quantities are positive; budget values are non-negative in SQL and strictly positive at create
  time; currency codes are three uppercase characters and API input uses an ISO 4217 allow-list.
- Evaluation deadlines cannot precede submission deadlines.
- Requirement weights stay within 0–100 and their operator/value compatibility is validated by
  Pydantic before persistence.
- A tenant cannot register the same PDF digest twice, and one document maps to at most one
  quotation.
- Extracted fields preserve a source document/page/excerpt and explicit confidence/verification
  state; a missing value is not represented as a successful extraction.
- Workflow `(organization_id, idempotency_key)` and checkpoint `(workflow_id, version)` constraints
  prevent duplicate execution history.
- Approval tokens and audit event hashes are unique. Only the token digest is persisted.

## Migrations

Alembic configuration lives under `apps/api`. The first revision creates organizations, users, and
procurement requests; the second creates the complete procurement, evidence, workflow, approval,
and audit domain. A clean SQLite upgrade/downgrade smoke test is in
`apps/api/tests/test_migrations.py`.

From the repository root:

```powershell
Push-Location apps/api
..\..\.venv\Scripts\python.exe -m alembic upgrade head
..\..\.venv\Scripts\python.exe -m alembic current
Pop-Location
```

For production, set `DATABASE_URL` to a backed-up PostgreSQL database, run `upgrade head` as a
pre-deploy step, then start application workers. Do not run `Base.metadata.create_all()` as a
deployment substitute; schema evolution belongs in reviewed migrations.
