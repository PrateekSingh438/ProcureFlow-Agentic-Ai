# ProcureFlow architecture

## Phase 0 boundaries

Phase 0 establishes deployable service boundaries without implementing the
procurement domain. The browser communicates with the Next.js service. Next.js
proxies readiness checks to FastAPI over the internal Docker network. FastAPI
owns dependency probes for PostgreSQL and Redis.

```mermaid
flowchart LR
    Browser[Browser] --> Web[Next.js web]
    Web -->|/api/health proxy| API[FastAPI API]
    API -->|SELECT 1| DB[(PostgreSQL)]
    API -->|PING| Cache[(Redis)]
```

The API exposes liveness separately from readiness:

- `/health/live` proves that the process can answer requests.
- `/health/ready` proves that PostgreSQL and Redis are reachable.
- `/health` is a convenience alias for readiness.

Later phases add authentication, domain models, MCP services, LangGraph
workflows, document processing, evaluation, and approvals. Their directories are
reserved but intentionally contain no premature implementation.

