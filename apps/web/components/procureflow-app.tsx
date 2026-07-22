"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { AppShell, type AppView } from "@/components/app-shell";
import { ApprovalCenter } from "@/components/approval-center";
import { AuditLog } from "@/components/audit-log";
import { AuthScreen } from "@/components/auth-screen";
import { ClarificationCenter } from "@/components/clarification-center";
import { CreateRequest } from "@/components/create-request";
import { Dashboard } from "@/components/dashboard";
import { RequestDetail } from "@/components/request-detail";
import { EmptyState, ErrorState, WorkspaceLoading } from "@/components/status";
import { Card } from "@/components/ui/card";
import {
  ACCESS_TOKEN_STORAGE_KEY,
  ProcurementApiClient,
  SessionExpiredError,
} from "@/lib/api-client";
import type { ProcurementRequest, Workspace } from "@/lib/procurement";

type AuthState = "signed_out" | "loading" | "ready" | "expired" | "error";
type WorkspaceMode = "demo" | "live";
type RecordedDecision = { requestId: string; decision: "approved" | "rejected" };
const DEMO_MODE_AVAILABLE = process.env.NEXT_PUBLIC_DEMO_MODE !== "false";

function withRecordedDecision(
  workspace: Workspace,
  requestId: string,
  decision: "approved" | "rejected",
  note: string,
  recordedAt: string,
) {
  return {
    ...workspace,
    requests: workspace.requests.map((item) =>
      item.id === requestId
        ? {
            ...item,
            status: decision,
            progress: 100,
            audit: [
              {
                id: `decision-${recordedAt}`,
                actor: workspace.user.name,
                action:
                  decision === "approved"
                    ? "Recommendation approved"
                    : "Recommendation rejected",
                object: item.title,
                timestamp: recordedAt,
                detail: note || "Decision recorded without an additional note.",
                tone: decision === "approved" ? "success" : "warning",
              },
              ...item.audit,
            ],
          }
        : item,
    ),
  } satisfies Workspace;
}

export function ProcureFlowApp() {
  const liveClient = useMemo(
    () =>
      new ProcurementApiClient({
        demo: false,
        getAccessToken: () =>
          typeof window === "undefined"
            ? null
            : window.sessionStorage.getItem(ACCESS_TOKEN_STORAGE_KEY),
      }),
    [],
  );
  const demoClient = useMemo(() => new ProcurementApiClient({ demo: true }), []);
  const [mode, setMode] = useState<WorkspaceMode>("live");
  const [auth, setAuth] = useState<AuthState>("signed_out");
  const [workspace, setWorkspace] = useState<Workspace>();
  const [lastDecision, setLastDecision] = useState<RecordedDecision>();
  const [view, setView] = useState<AppView>("dashboard");
  const [selectedId, setSelectedId] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [error, setError] = useState(
    "We couldn't reach the procurement API. Check the service connection and try again.",
  );

  const expireSession = useCallback(() => {
    window.sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
    setWorkspace(undefined);
    setMode("live");
    setAuth("expired");
  }, []);

  const acceptWorkspace = useCallback((loaded: Workspace, nextMode: WorkspaceMode) => {
    setMode(nextMode);
    setWorkspace(loaded);
    setSelectedId((current) =>
      loaded.requests.some((item) => item.id === current)
        ? current
        : (loaded.requests[0]?.id ?? ""),
    );
    setView("dashboard");
    setLastDecision(undefined);
    setAuth("ready");
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const authenticated = await liveClient.login(email, password);
      window.sessionStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, authenticated.access_token);
      try {
        acceptWorkspace(await liveClient.workspace(), "live");
      } catch (caught) {
        window.sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
        throw caught;
      }
    },
    [acceptWorkspace, liveClient],
  );

  const enterDemo = useCallback(async () => {
    if (!DEMO_MODE_AVAILABLE) return;
    setAuth("loading");
    window.sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
    acceptWorkspace(await demoClient.workspace(), "demo");
  }, [acceptWorkspace, demoClient]);

  useEffect(() => {
    const token = window.sessionStorage.getItem(ACCESS_TOKEN_STORAGE_KEY);
    if (!token) return;
    let active = true;
    setAuth("loading");
    void liveClient
      .workspace()
      .then((loaded) => {
        if (active) acceptWorkspace(loaded, "live");
      })
      .catch((caught: unknown) => {
        if (!active) return;
        if (caught instanceof SessionExpiredError) expireSession();
        else {
          setError(caught instanceof Error ? caught.message : "The workspace could not be loaded.");
          setAuth("error");
        }
      });
    return () => {
      active = false;
    };
  }, [acceptWorkspace, expireSession, liveClient]);

  useEffect(() => {
    if (auth !== "ready" || mode !== "live") return;
    let active = true;
    const interval = window.setInterval(() => {
      void liveClient
        .workspace()
        .then((loaded) => {
          if (active) setWorkspace(loaded);
        })
        .catch((caught: unknown) => {
          if (active && caught instanceof SessionExpiredError) expireSession();
        });
    }, 10_000);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [auth, expireSession, liveClient, mode]);

  const client = mode === "demo" ? demoClient : liveClient;
  const selected =
    workspace?.requests.find((request) => request.id === selectedId) ?? workspace?.requests[0];
  const approvalRequest = workspace?.requests.find(
    (request) =>
      request.status === "awaiting_approval" &&
      request.recommendation?.outcome === "recommend_vendor",
  );
  const lastDecisionRequest = lastDecision
    ? workspace?.requests.find((request) => request.id === lastDecision.requestId)
    : undefined;
  const approvalDisplayRequest = lastDecision && lastDecisionRequest
    ? { ...lastDecisionRequest, status: lastDecision.decision }
    : approvalRequest;
  const clarifications = workspace?.requests.flatMap((request) => request.clarifications) ?? [];
  const openClarificationCount = clarifications.filter((item) => item.status === "open").length;
  const approvalCount = workspace?.requests.filter(
    (request) =>
      request.status === "awaiting_approval" &&
      request.recommendation?.outcome === "recommend_vendor",
  ).length ?? 0;
  const openRequest = (id: string) => {
    setLastDecision(undefined);
    setSelectedId(id);
    setView("request");
  };

  const navigate = (destination: AppView) => {
    setLastDecision(undefined);
    setView(destination);
  };

  const createRequest = async (
    payload: Pick<
      ProcurementRequest,
      "title" | "description" | "budget" | "currency" | "dueDate" | "requirements"
    >,
  ) => {
    try {
      const created = await client.createRequest(payload);
      setWorkspace((current) =>
        current ? { ...current, requests: [created, ...current.requests] } : current,
      );
      setSelectedId(created.id);
    } catch (caught) {
      if (caught instanceof SessionExpiredError) expireSession();
      throw caught;
    }
  };

  const decide = async (decision: "approved" | "rejected", note: string) => {
    if (!approvalRequest) return;
    try {
      const recorded = await client.decide(approvalRequest.id, decision, note);
      setLastDecision({ requestId: approvalRequest.id, decision });
      if (client.isDemo) {
        setWorkspace((current) =>
          current
            ? withRecordedDecision(
                current,
                approvalRequest.id,
                decision,
                recorded.note,
                recorded.recordedAt,
              )
            : current,
        );
      } else {
        try {
          setWorkspace(await client.workspace());
        } catch (caught) {
          if (caught instanceof SessionExpiredError) {
            expireSession();
            return;
          }
          // The decision response is authoritative even if the follow-up projection
          // is temporarily unavailable, so keep the action one-shot in this tab.
          setWorkspace((current) =>
            current
              ? withRecordedDecision(
                  current,
                  approvalRequest.id,
                  decision,
                  recorded.note,
                  recorded.recordedAt,
                )
              : current,
          );
        }
      }
    } catch (caught) {
      if (caught instanceof SessionExpiredError) expireSession();
      throw caught;
    }
  };

  const uploadQuotation = async (file: File) => {
    if (!selected) throw new Error("Open a procurement request before uploading a quotation.");
    try {
      await client.uploadQuotation(selected.id, file);
      if (!client.isDemo) setWorkspace(await client.workspace());
    } catch (caught) {
      if (caught instanceof SessionExpiredError) expireSession();
      throw caught;
    }
  };

  const startEvaluation = async () => {
    if (!selected) throw new Error("Open a procurement request before starting evaluation.");
    try {
      let workflow = await client.startEvaluation(selected);
      for (let attempt = 0; workflow.status === "running" && attempt < 4; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 350));
        workflow = await client.workflow(workflow.id);
      }
      if (!client.isDemo) setWorkspace(await client.workspace());
    } catch (caught) {
      if (caught instanceof SessionExpiredError) expireSession();
      throw caught;
    }
  };

  const signOut = () => {
    window.sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
    setWorkspace(undefined);
    setMode("live");
    setAuth("signed_out");
  };

  if (auth === "signed_out" || auth === "expired") {
    return (
      <AuthScreen
        demoAvailable={DEMO_MODE_AVAILABLE}
        expired={auth === "expired"}
        onDemo={enterDemo}
        onSignIn={signIn}
      />
    );
  }
  if (auth === "loading") return <WorkspaceLoading />;
  if (auth === "error" || !workspace) {
    return (
      <main className="mx-auto grid min-h-screen max-w-xl place-items-center px-5">
        <ErrorState message={error} onRetry={() => setAuth("signed_out")} />
      </main>
    );
  }

  return (
    <AppShell
      approvalCount={approvalCount}
      clarificationCount={openClarificationCount}
      demoMode={client.isDemo}
      onCreate={() => setCreateOpen(true)}
      onNavigate={navigate}
      onSignOut={signOut}
      user={workspace.user}
      view={view}
    >
      {view === "dashboard" ? (
        <Dashboard
          onCreate={() => setCreateOpen(true)}
          onOpen={openRequest}
          requests={workspace.requests}
          user={workspace.user}
        />
      ) : null}
      {view === "request" && selected ? (
        <RequestDetail
          demoMode={client.isDemo}
          onApproval={() => setView("approvals")}
          onBack={() => setView("dashboard")}
          onQuotationUpload={uploadQuotation}
          onStartEvaluation={startEvaluation}
          request={selected}
        />
      ) : null}
      {view === "clarifications" ? (
        <ClarificationCenter
          clarifications={clarifications}
          onAnswer={client.isDemo ? async () => undefined : undefined}
        />
      ) : null}
      {view === "approvals" && approvalDisplayRequest ? (
        <ApprovalCenter onDecision={decide} request={approvalDisplayRequest} />
      ) : null}
      {view === "approvals" && !approvalDisplayRequest ? (
        <div><header><h1 className="font-display text-3xl font-semibold">Approval center</h1></header><Card className="mt-7 rounded-2xl p-5 shadow-sm"><EmptyState copy="Evaluated requests will appear here when they require an approval decision." title="No decisions awaiting approval" /></Card></div>
      ) : null}
      {view === "audit" ? (
        <AuditLog events={workspace.requests.flatMap((request) => request.audit)} />
      ) : null}
      {createOpen ? (
        <CreateRequest
          demoMode={client.isDemo}
          onClose={() => {
            setCreateOpen(false);
            if (selectedId.startsWith("demo-")) setView("request");
          }}
          onSubmit={createRequest}
        />
      ) : null}
    </AppShell>
  );
}
