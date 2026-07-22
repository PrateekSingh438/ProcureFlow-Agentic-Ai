# ProcureFlow MCP servers

ProcureFlow provides five independent, typed MCP services for vendor data,
quotation analysis, procurement policy, procurement workflows, and controlled
communication. They share authentication, tenant isolation, RBAC, timeout,
idempotency, rate-limit, audit, and structured error contracts.

## Install

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install --no-build-isolation -e .\mcp-servers
```

## Run

Each command starts one service over stdio by default:

```powershell
procureflow-vendor-mcp
procureflow-quotation-mcp
procureflow-policy-mcp
procureflow-procurement-mcp
procureflow-communication-mcp
```

Set `MCP_TRANSPORT` to `sse` or `streamable-http` for a network
transport, and configure the corresponding host, port, and allowed-host/origin
environment values before exposing a service.

The bundled identities and in-memory stores are safe demo fixtures only. A
managed deployment must replace them with verified OAuth identities and
transactional persistence. The communication service uses a mock inbox and
does not send external messages.

See [OPERATIONS.md](./OPERATIONS.md) for runtime guidance and
[`docs/mcp-contracts.md`](../docs/mcp-contracts.md) for the complete tool and
error contracts.
