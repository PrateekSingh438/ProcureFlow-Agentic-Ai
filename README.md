# ProcureFlow

ProcureFlow is an evidence-first, human-governed platform for evaluating vendor
quotations and procurement requests. This repository currently contains the
verified **Phase 0 project bootstrap** described by
`PROCUREFLOW_CODEX_BUILD_SPEC.md`.

## What is included

- A responsive Next.js frontend with live service-readiness reporting.
- A typed FastAPI backend with liveness and dependency-aware readiness probes.
- PostgreSQL and Redis wired through Docker Compose health checks.
- Reproducible linting, type checking, unit tests, builds, and GitHub Actions.
- Production-oriented, non-root Docker images and safe environment defaults.

Procurement domain models, authentication, MCP servers, and LangGraph workflows
are deliberately deferred to their specified phases.

## Quick start

Prerequisite: Docker Desktop (or Docker Engine with the Compose plugin).

```bash
docker compose up --build
```

Then open:

- Web application: <http://localhost:3000>
- API documentation: <http://localhost:8000/docs>
- API readiness: <http://localhost:8000/health/ready>

Compose provides safe local defaults. To customize them, copy `.env.example` to
`.env` and edit the values. Stop the stack with `docker compose down`; add `-v`
only when you intentionally want to remove local database and Redis data.

## Local development without Docker

Use Python 3.12+, Node.js 22+, a running PostgreSQL instance, and Redis.

```bash
python -m venv .venv
# PowerShell: .venv\Scripts\Activate.ps1
# bash/zsh: source .venv/bin/activate
python -m pip install -e "apps/api[dev]"
npm install
```

Copy `.env.example` to `.env`, change `DATABASE_URL` and `REDIS_URL` if needed,
then run the services in separate terminals:

```bash
python -m app
npm run dev:web
```

## Quality checks

Backend:

```bash
python -m ruff check apps/api scripts
python -m mypy apps/api/app
python -m pytest apps/api/tests
```

Frontend:

```bash
npm run lint
npm run typecheck
npm run test
npm run build
```

The CI workflow runs these checks and a complete four-service Compose smoke
test. See `docs/phase-0.md` for the scope, dependency list, environment contract,
service definitions, and acceptance gate.

## Repository map

```text
apps/api                 FastAPI service
apps/web                 Next.js application
docs                     Architecture and phase records
infra/docker             Container images
infra/compose            Compose notes
mcp-servers              Reserved for Phase 5
packages                 Reserved for shared schemas and evaluation data
scripts                  Smoke-test utilities
```

## Security

No real credentials belong in this repository. AI provider keys are optional in
Phase 0 and intentionally empty in `.env.example`. Readiness errors are
sanitized so dependency URLs and credentials are never returned to clients.
