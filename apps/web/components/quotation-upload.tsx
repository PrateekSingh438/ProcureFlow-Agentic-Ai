"use client";

import { Check, FileText, LockKeyhole, ShieldCheck, UploadCloud, X } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export const MAX_QUOTE_BYTES = 15 * 1024 * 1024;

export function validateQuoteFile(file: Pick<File, "name" | "size" | "type">): string | null {
  const extensionIsPdf = file.name.toLowerCase().endsWith(".pdf");
  if (file.type !== "application/pdf" || !extensionIsPdf) return "Only PDF quotations are accepted.";
  if (file.size === 0) return "This PDF is empty.";
  if (file.size > MAX_QUOTE_BYTES) return "PDFs must be 15 MB or smaller.";
  return null;
}

type UploadItem = {
  id: string;
  name: string;
  size: number;
  progress: number;
  status: "uploading" | "scanning" | "ready" | "failed";
};

export function QuotationUpload({
  demoMode = true,
  onUpload,
  verifiedCount = 0,
}: {
  demoMode?: boolean;
  onUpload?: (file: File) => Promise<void>;
  verifiedCount?: number;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string>();
  const [uploads, setUploads] = useState<UploadItem[]>([]);

  const updateUpload = (id: string, update: Partial<UploadItem>) => {
    setUploads((items) => items.map((item) => (item.id === id ? { ...item, ...update } : item)));
  };

  const processFile = async (file?: File) => {
    if (!file) return;
    const validation = validateQuoteFile(file);
    if (validation) {
      setError(validation);
      return;
    }
    setError(undefined);
    const id = `${file.name}-${Date.now()}`;
    setUploads((items) => [
      ...items,
      { id, name: file.name, size: file.size, progress: 22, status: "uploading" },
    ]);
    if (demoMode) {
      window.setTimeout(() => updateUpload(id, { progress: 68, status: "scanning" }), 450);
      window.setTimeout(() => updateUpload(id, { progress: 100, status: "ready" }), 1050);
      return;
    }
    updateUpload(id, { progress: 68, status: "scanning" });
    try {
      if (!onUpload) throw new Error("Live quotation upload is not configured.");
      await onUpload(file);
      updateUpload(id, { progress: 100, status: "ready" });
    } catch (caught) {
      updateUpload(id, { progress: 0, status: "failed" });
      setError(caught instanceof Error ? caught.message : "The quotation could not be uploaded.");
    }
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    void processFile(event.dataTransfer.files[0]);
  };

  return (
    <section aria-labelledby="quotation-upload-title">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="font-display text-xl font-semibold" id="quotation-upload-title">Quotation intake</h2>
          <p className="mt-1 text-xs leading-5 text-ink/45">Files are type-checked, fingerprinted, and parsed inside the tenant boundary.</p>
        </div>
        <div className="flex gap-2">
          <Badge tone="success"><ShieldCheck className="mr-1.5" size={12} /> {verifiedCount} verified</Badge>
          <Badge tone="neutral">PDF · max 15 MB</Badge>
        </div>
      </div>

      <div
        className={cn(
          "mt-4 rounded-2xl border-2 border-dashed px-5 py-8 text-center transition",
          dragging ? "border-evergreen bg-mint/15" : "border-ink/15 bg-white/45 hover:border-evergreen/40",
        )}
        onDragEnter={() => setDragging(true)}
        onDragLeave={() => setDragging(false)}
        onDragOver={(event) => event.preventDefault()}
        onDrop={drop}
      >
        <input
          accept="application/pdf,.pdf"
          aria-label="Choose quotation PDF"
          className="sr-only"
          onChange={(event) => void processFile(event.target.files?.[0])}
          ref={input}
          type="file"
        />
        <span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-evergreen/[0.08] text-evergreen"><UploadCloud size={21} /></span>
        <p className="mt-4 text-sm font-semibold">Drop a vendor quotation here</p>
        <p className="mt-1 text-xs text-ink/40">or choose a PDF from your device</p>
        <Button className="mt-4" onClick={() => input.current?.click()}>Choose secure file</Button>
      </div>
      {error ? (
        <div className="mt-3 flex items-center justify-between rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700" role="alert">
          <span>{error}</span>
          <button aria-label="Dismiss upload error" onClick={() => setError(undefined)} type="button"><X size={15} /></button>
        </div>
      ) : null}

      {uploads.length ? (
        <div aria-live="polite" className="mt-3 space-y-2">
          {uploads.map((upload) => (
            <div className="rounded-xl border border-ink/10 bg-white p-3" key={upload.id}>
              <div className="flex items-center gap-3">
                <span className="grid h-9 w-9 place-items-center rounded-lg bg-red-50 text-red-700"><FileText size={17} /></span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-semibold">{upload.name}</p>
                  <p className="mt-0.5 text-[10px] text-ink/40">
                    {(upload.size / 1024 / 1024).toFixed(1)} MB · {upload.status === "ready" ? (demoMode ? "Demo preview complete" : "Uploaded and processed") : upload.status === "failed" ? "Upload failed" : upload.status === "scanning" ? (demoMode ? "Preparing demo preview" : "Validating and extracting") : "Uploading"}
                  </p>
                </div>
                {upload.status === "ready" ? <Check className="text-emerald-700" size={18} /> : <span className="text-[10px] font-bold text-evergreen">{upload.progress}%</span>}
              </div>
              <div className="mt-2 h-1 overflow-hidden rounded-full bg-ink/[0.07]"><div className="h-full rounded-full bg-evergreen transition-all" style={{ width: `${upload.progress}%` }} /></div>
            </div>
          ))}
        </div>
      ) : null}
      <p className="mt-3 flex items-center gap-1.5 text-[10px] text-ink/40"><LockKeyhole size={12} /> Files remain private to your organization; PDF type and header checks run before parsing.</p>
    </section>
  );
}
