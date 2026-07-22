import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthScreen } from "@/components/auth-screen";
import { CreateRequest } from "@/components/create-request";
import { ProcureFlowApp } from "@/components/procureflow-app";
import { ACCESS_TOKEN_STORAGE_KEY } from "@/lib/api-client";
import { demoWorkspace } from "@/lib/demo-data";

afterEach(() => {
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function enterDemo() {
  const user = userEvent.setup();
  render(<ProcureFlowApp />);
  await user.click(screen.getByRole("button", { name: "Explore seeded demo" }));
  expect(await screen.findByRole("heading", { name: /Good (morning|afternoon|evening), Maya\./ })).toBeInTheDocument();
  return user;
}

describe("ProcureFlow primary journey", () => {
  it("moves from the dashboard to a source-linked recommendation", async () => {
    const user = await enterDemo();
    const requestRow = screen
      .getAllByRole("button", { name: /PF-1048/ })
      .find((button) => !button.hasAttribute("aria-label"));
    expect(requestRow).toBeDefined();
    await user.click(requestRow as HTMLButtonElement);

    expect(await screen.findByRole("heading", { name: "Engineering laptops · Q3 refresh" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Vendor comparison" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open evidence viewer" }));
    const dialog = screen.getByRole("dialog", { name: /Aperture Technologies/ });
    expect(within(dialog).getByText("$116,340")).toBeInTheDocument();
    expect(within(dialog).getByText(/Grand total for 42 configured units/)).toBeInTheDocument();
  });

  it("creates editable requirements from a natural-language brief", async () => {
    const user = await enterDemo();
    await user.click(screen.getByRole("button", { name: "Create request" }));
    expect(screen.getByRole("dialog", { name: "Describe the need" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Extract requirements" }));

    expect(await screen.findByRole("heading", { name: "Extracted requirements" })).toBeInTheDocument();
    expect(screen.getByDisplayValue("32 GB minimum")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Memory requirement value"));
    await user.type(screen.getByLabelText("Memory requirement value"), "64 GB minimum");
    await user.click(screen.getByRole("button", { name: "Create secure request" }));
    expect(await screen.findByRole("heading", { name: "Ready for quotations" })).toBeInTheDocument();
  });

  it("requires a reason before a rejection can be confirmed", async () => {
    const user = await enterDemo();
    await user.click(screen.getByRole("button", { name: /Approvals/ }));
    expect(await screen.findByRole("heading", { name: "Approval center" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reject" }));
    const dialog = screen.getByRole("dialog", { name: "Reject this recommendation?" });
    expect(within(dialog).getByRole("button", { name: /Confirm rejection/ })).toBeDisabled();
    await user.type(within(dialog).getByLabelText("Reason for rejection (required)"), "Need revised support terms.");
    await user.click(within(dialog).getByRole("button", { name: /Confirm rejection/ }));
    await waitFor(() => expect(screen.getByText("Decision recorded")).toBeInTheDocument());
  });

  it("keeps clarification answering as an explicit local demo interaction", async () => {
    const user = await enterDemo();
    await user.click(screen.getByRole("button", { name: /Clarifications/ }));

    expect(await screen.findByLabelText("Your decision context")).toBeInTheDocument();
    await user.type(
      screen.getByLabelText("Your decision context"),
      "Loan units satisfy the demo scenario.",
    );
    await user.click(screen.getByRole("button", { name: /Save answer & resume/ }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Clarification saved and evaluation resumed.",
    );
    expect(screen.getByText("Loan units satisfy the demo scenario.")).toBeInTheDocument();
  });
});

describe("authentication states", () => {
  it("keeps seeded procurement facts out of the live request form", async () => {
    const user = userEvent.setup();
    render(<CreateRequest demoMode={false} onClose={vi.fn()} onSubmit={vi.fn()} />);

    const brief = screen.getByLabelText("What do you need?");
    expect(brief).toHaveValue("");
    await user.type(brief, "Need 50 software seats. Must include single sign-on.");
    await user.click(screen.getByRole("button", { name: "Extract requirements" }));

    expect(await screen.findByDisplayValue("Need 50 software seats")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Must include single sign-on")).toBeInTheDocument();
    expect(screen.queryByDisplayValue("32 GB minimum")).not.toBeInTheDocument();
  });

  it("hides the seeded demo entry point when production disables demo mode", () => {
    render(<AuthScreen demoAvailable={false} onSignIn={() => undefined} />);
    expect(screen.queryByRole("button", { name: "Explore seeded demo" })).not.toBeInTheDocument();
    expect(screen.getByText("Use your organization account to enter the secure workspace.")).toBeInTheDocument();
  });

  it("renders an explicit expired-session recovery state", () => {
    render(<AuthScreen expired onSignIn={() => undefined} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Your session expired");
  });

  it("validates missing credentials without submitting", async () => {
    const user = userEvent.setup();
    render(<AuthScreen onSignIn={() => undefined} />);
    await user.click(screen.getByRole("button", { name: /Sign in securely/ }));
    expect(screen.getByText("Enter your work email.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
  });

  it("signs into a live tenant, stores the access token for the tab, and records approval", async () => {
    const liveWorkspace = structuredClone(demoWorkspace);
    liveWorkspace.user = {
      name: "Maya Chen",
      email: "maya@northstar.example",
      role: "Manager",
      organization: "Northstar Systems",
    };
    const fetcher = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      void _init;
      const url = String(input);
      if (url.endsWith("/api/v1/auth/login")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            access_token: "live-access-token",
            refresh_token: "live-refresh-token",
            token_type: "bearer",
            expires_in: 900,
            user: {
              id: "00000000-0000-0000-0000-000000000001",
              name: "Maya Chen",
              email: "maya@northstar.example",
              role: "manager",
              organization_id: "00000000-0000-0000-0000-000000000002",
              is_active: true,
              created_at: "2026-07-21T00:00:00Z",
              updated_at: "2026-07-21T00:00:00Z",
            },
          }),
        };
      }
      if (url.endsWith("/api/v1/workspace")) {
        return { ok: true, status: 200, json: async () => liveWorkspace };
      }
      if (url.endsWith("/approval")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            requestId: "req-1048",
            decision: "approved",
            note: "Evidence reviewed.",
            recordedAt: "2026-07-21T12:00:00Z",
          }),
        };
      }
      return { ok: false, status: 404, json: async () => ({ detail: "Not found" }) };
    });
    vi.stubGlobal("fetch", fetcher);
    const user = userEvent.setup();
    render(<ProcureFlowApp />);

    await user.type(screen.getByLabelText("Work email"), "maya@northstar.example");
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: /Sign in securely/ }));

    expect(await screen.findByRole("heading", { name: /Good (morning|afternoon|evening), Maya\./ })).toBeInTheDocument();
    expect(window.sessionStorage.getItem(ACCESS_TOKEN_STORAGE_KEY)).toBe("live-access-token");
    await user.click(screen.getByRole("button", { name: /Approvals/ }));
    await user.click(await screen.findByRole("button", { name: "Approve recommendation" }));
    await user.type(screen.getByLabelText("Approval note (optional)"), "Evidence reviewed.");
    await user.click(screen.getByRole("button", { name: /Confirm approval/ }));

    expect(await screen.findByText("Decision recorded")).toBeInTheDocument();
    const approvalCall = fetcher.mock.calls.find(([url]) => String(url).endsWith("/approval"));
    expect(approvalCall?.[1]).toEqual(
      expect.objectContaining({
        headers: expect.objectContaining({ Authorization: "Bearer live-access-token" }),
      }),
    );
  });

  it("parses and renders an open live clarification whose answer is null", async () => {
    const liveWorkspace = structuredClone(demoWorkspace);
    liveWorkspace.requests = [structuredClone(liveWorkspace.requests[0])];
    liveWorkspace.requests[0].clarifications = [
      {
        id: "00000000-0000-0000-0000-000000000601",
        question: "Should delivery include installation at every office?",
        context: "The uploaded quotation lists delivery but does not define installation scope.",
        requestedAt: "2026-07-22T08:30:00Z",
        status: "open",
        answer: null,
      },
    ];
    window.sessionStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, "live-access-token");
    const fetcher = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => liveWorkspace,
    });
    vi.stubGlobal("fetch", fetcher);
    const user = userEvent.setup();

    render(<ProcureFlowApp />);

    expect(
      await screen.findByRole("heading", { name: /Good (morning|afternoon|evening), Maya\./ }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Clarifications/ }));

    expect(
      await screen.findByRole("heading", { name: "Clarification center" }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText("Should delivery include installation at every office?"),
    ).toHaveLength(2);
    expect(screen.queryByLabelText("Your decision context")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Awaiting authenticated vendor response",
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Manager-entered text is not accepted here as a vendor response.",
    );
    expect(screen.queryByText("Recorded answer")).not.toBeInTheDocument();
  });
});
