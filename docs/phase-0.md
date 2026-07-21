# Phase 0 implementation contract

## Exact scope

- npm-workspace monorepo with a Next.js web application and FastAPI service.
- PostgreSQL and Redis runtime services.
- Dependency-aware health endpoints and a frontend service-status view.
- Docker images, Docker Compose, automated checks, and smoke-test tooling.
- Lint, type-check, unit-test, build, and CI configuration.

Authentication, procurement records, quotations, MCP tools, LangGraph nodes, and
AI calls begin in later phases and are out of scope here.

## File structure

```text
apps/
  api/                  FastAPI package and tests
  web/                  Next.js application and tests
docs/                   Architecture and phase documentation
infra/
  compose/              Compose notes
  docker/               Production Dockerfiles
mcp-servers/            Reserved for Phase 5
packages/               Reserved for shared packages
scripts/                Cross-platform smoke tooling
.github/workflows/      Continuous integration
docker-compose.yml      One-command local stack
```

## Dependencies

The backend uses FastAPI, Pydantic Settings, SQLAlchemy, asyncpg, Redis,
LangChain, LangGraph, and the official MCP SDK. Test tooling includes pytest,
pytest-asyncio, HTTPX, Ruff, and mypy.

The frontend uses Next.js, React, TanStack Query, Zod, Recharts, Lucide icons,
and shadcn-compatible styling primitives. Test tooling includes Vitest, Testing
Library, jsdom, ESLint, and TypeScript.

## Environment variables

`.env.example` documents application identity, ports, CORS origins, dependency
timeouts, PostgreSQL, Redis, frontend API URLs, and optional AI-provider keys.
`DATABASE_URL` and `REDIS_URL` are required by the API. Docker Compose supplies
safe development values without committing secrets.

## Verification commands

```bash
python -m ruff check apps/api scripts
python -m mypy apps/api/app
python -m pytest apps/api/tests
npm run lint
npm run typecheck
npm run test
npm run build
docker compose up --build
```

## Docker services

- `postgres`: PostgreSQL 16 with a persistent volume and `pg_isready` probe.
- `redis`: Redis 7.4 with AOF persistence and a `PING` probe.
- `api`: FastAPI, gated on healthy PostgreSQL and Redis.
- `web`: Next.js, gated on a ready API.

## Acceptance criteria

The phase passes only when the frontend and backend start, PostgreSQL and Redis
connect successfully, Compose starts every service from one command, lint and
type checks pass, all initial tests pass, and missing/invalid/unavailable
dependency cases fail safely with actionable health output.

