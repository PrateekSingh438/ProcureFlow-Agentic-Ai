# ProcureFlow MCP services

The five services are packaged together for dependency reuse but run as five
independent MCP processes. No Docker runtime or external service is required
for the public demo.

Install the package from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install --no-build-isolation -e .\mcp-servers
```

Then run any stdio service independently:

```powershell
procureflow-vendor-mcp
procureflow-quotation-mcp
procureflow-policy-mcp
procureflow-procurement-mcp
procureflow-communication-mcp
```

Each non-health tool accepts a typed `request` and a `credential` containing a
bearer token. The isolated demo identities use `demo-requester-token`,
`demo-officer-token`, `demo-manager-token`, `demo-finance-token`, and
`demo-admin-token`. Those tokens are intentionally limited to the in-memory
`org-demo` dataset and must not be enabled in a production deployment.

Production deployments should place each server behind MCP OAuth, map the
verified transport identity into the shared `Identity` contract, and replace
the demo stores with transactional adapters. The public communication service
uses only its mock inbox; it never sends email or performs an external side
effect.

Every tool returns the same success/error envelope. Clients must retry only
when `error.retryable` is true and should log the returned `correlation_id`.
