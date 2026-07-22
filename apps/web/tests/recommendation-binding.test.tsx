import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApprovalCenter } from "@/components/approval-center";
import { Dashboard } from "@/components/dashboard";
import { RequestDetail } from "@/components/request-detail";
import { demoWorkspace } from "@/lib/demo-data";

function serverBoundRequest() {
  const request = structuredClone(demoWorkspace.requests[0]);
  request.quotes[0].score = 100;
  request.quotes[0].total = 1;
  request.quotes[0].isRecommended = false;
  request.quotes[2].isRecommended = true;
  request.recommendation = {
    outcome: "recommend_vendor",
    vendorId: request.quotes[2].vendorId ?? null,
    vendor: "Server-selected supplier",
    quotationId: request.quotes[2].id,
    amount: 98765,
    currency: "USD",
    finalScore: 71,
    confidence: "medium",
    reason: "Persisted by the workflow after policy evaluation.",
    approvalStatus: "pending",
  };
  return request;
}

describe("authoritative recommendation binding", () => {
  it("does not present insufficient-evidence completion as approval", () => {
    const request = serverBoundRequest();
    request.status = "manual_review";
    request.recommendation = {
      outcome: "insufficient_evidence",
      vendorId: null,
      vendor: null,
      quotationId: null,
      amount: null,
      currency: null,
      finalScore: null,
      confidence: "low",
      reason: "The persisted evidence is incomplete.",
      approvalStatus: "not_actionable",
    };

    render(
      <Dashboard
        now={new Date("2026-07-22T09:00:00")}
        onCreate={vi.fn()}
        onOpen={vi.fn()}
        requests={[request]}
        user={demoWorkspace.user}
      />,
    );

    expect(screen.getAllByText("Manual review").length).toBeGreaterThan(0);
    expect(screen.queryByText("Approved")).not.toBeInTheDocument();
  });

  it("shows the immutable server action on the dashboard instead of sorting quotes", () => {
    const request = serverBoundRequest();

    render(
      <Dashboard
        now={new Date("2026-07-22T09:00:00")}
        onCreate={vi.fn()}
        onOpen={vi.fn()}
        requests={[request]}
        user={demoWorkspace.user}
      />,
    );

    expect(screen.getByText(/Server-selected supplier is the workflow/)).toBeInTheDocument();
    expect(screen.getByText("$98,765")).toBeInTheDocument();
    expect(screen.getByText("71 / 100 final score")).toBeInTheDocument();
    expect(screen.queryByText(/highest displayed score/i)).not.toBeInTheDocument();
  });

  it("uses the same vendor, quotation, amount, currency, and score at approval", () => {
    const request = serverBoundRequest();

    render(<ApprovalCenter onDecision={vi.fn()} request={request} />);

    expect(screen.getByRole("heading", { name: "Server-selected supplier" })).toBeInTheDocument();
    expect(screen.getByText(/\$98,765/)).toBeInTheDocument();
    expect(screen.getByText("71", { exact: true })).toBeInTheDocument();
    expect(screen.getByText(request.quotes[2].id)).toBeInTheDocument();
    expect(screen.queryByText("Aperture Technologies")).not.toBeInTheDocument();
  });

  it("renders failed extraction distinctly and prevents evaluating failed-only quotes", () => {
    const request = serverBoundRequest();
    request.status = "collecting_quotes";
    request.quotes = request.quotes.map((quote) => ({ ...quote, status: "failed" as const }));

    render(
      <RequestDetail
        demoMode={false}
        onApproval={vi.fn()}
        onBack={vi.fn()}
        onStartEvaluation={vi.fn()}
        request={request}
      />,
    );

    expect(screen.queryByRole("button", { name: /start evaluation/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /quotations/i }));
    expect(screen.getAllByText("Failed")[0]).toHaveClass("text-red-800");
    expect(screen.getAllByText(/extraction failed/i)).toHaveLength(request.quotes.length);
  });
});
