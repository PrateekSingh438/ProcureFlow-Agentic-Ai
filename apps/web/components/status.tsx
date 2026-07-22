import { AlertCircle, FileQuestion, LoaderCircle, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";

export function WorkspaceLoading() {
  return (
    <main className="grid min-h-screen place-items-center px-6">
      <div className="text-center" role="status">
        <span className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-evergreen text-white shadow-lg shadow-evergreen/20">
          <LoaderCircle className="animate-spin" size={22} />
        </span>
        <p className="mt-5 font-display text-lg font-semibold">Preparing your workspace</p>
        <p className="mt-1 text-sm text-ink/55">Loading evidence and workflow state…</p>
      </div>
    </main>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="rounded-3xl border border-red-200 bg-red-50 p-8 text-center" role="alert">
      <AlertCircle className="mx-auto text-red-700" size={26} />
      <h2 className="mt-3 font-display text-lg font-semibold">We couldn’t load this workspace</h2>
      <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-ink/65">{message}</p>
      <Button className="mt-5" onClick={onRetry}><RefreshCw size={15} /> Try again</Button>
    </div>
  );
}

export function EmptyState({ title, copy, action }: { title: string; copy: string; action?: React.ReactNode }) {
  return (
    <div className="rounded-3xl border border-dashed border-ink/20 bg-white/50 px-6 py-12 text-center">
      <FileQuestion className="mx-auto text-ink/30" size={30} />
      <h3 className="mt-4 font-display text-lg font-semibold">{title}</h3>
      <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-ink/55">{copy}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}
