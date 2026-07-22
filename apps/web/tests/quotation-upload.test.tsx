import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MAX_QUOTE_BYTES, QuotationUpload, validateQuoteFile } from "@/components/quotation-upload";

describe("quotation upload security boundary", () => {
  it("rejects disguised, empty, and oversized files", () => {
    expect(validateQuoteFile({ name: "quote.exe", type: "application/pdf", size: 120 })).toBe("Only PDF quotations are accepted.");
    expect(validateQuoteFile({ name: "quote.pdf", type: "application/pdf", size: 0 })).toBe("This PDF is empty.");
    expect(validateQuoteFile({ name: "quote.pdf", type: "application/pdf", size: MAX_QUOTE_BYTES + 1 })).toBe("PDFs must be 15 MB or smaller.");
  });

  it("shows a recoverable error and accepts a valid PDF", async () => {
    const user = userEvent.setup();
    render(<QuotationUpload />);
    const input = screen.getByLabelText("Choose quotation PDF");

    fireEvent.change(input, { target: { files: [new File(["unsafe"], "quote.txt", { type: "text/plain" })] } });
    expect(screen.getByRole("alert")).toHaveTextContent("Only PDF quotations are accepted");

    await user.click(screen.getByRole("button", { name: "Dismiss upload error" }));
    fireEvent.change(input, { target: { files: [new File(["%PDF-1.7 sample"], "Acme_quote.pdf", { type: "application/pdf" })] } });
    expect(await screen.findByText("Acme_quote.pdf")).toBeInTheDocument();
    expect(screen.getByText(/Uploading/)).toBeInTheDocument();
  });
});
