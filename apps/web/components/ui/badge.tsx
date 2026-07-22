import type { HTMLAttributes } from "react";

import { cn } from "@/lib/utils";

type BadgeProps = HTMLAttributes<HTMLSpanElement> & {
  tone?: "neutral" | "success" | "warning" | "danger" | "info";
};

export function Badge({ className, tone = "neutral", ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold tracking-wide",
        tone === "neutral" && "border-ink/10 bg-ink/[0.04] text-ink/70",
        tone === "success" && "border-emerald-700/15 bg-emerald-100 text-emerald-900",
        tone === "warning" && "border-amber-700/15 bg-amber-100 text-amber-950",
        tone === "danger" && "border-red-700/15 bg-red-50 text-red-800",
        tone === "info" && "border-blue-700/15 bg-blue-50 text-blue-800",
        className,
      )}
      {...props}
    />
  );
}
