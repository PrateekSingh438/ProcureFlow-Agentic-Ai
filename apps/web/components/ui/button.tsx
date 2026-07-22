import { LoaderCircle } from "lucide-react";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "@/lib/utils";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  loading?: boolean;
};

export function Button({ className, type = "button", variant = "secondary", loading = false, children, disabled, ...props }: ButtonProps) {
  return (
    <button
      className={cn(
        "inline-flex min-h-10 items-center justify-center gap-2 rounded-xl border px-4 text-sm font-semibold shadow-sm transition hover:-translate-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-evergreen focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-55 disabled:hover:translate-y-0",
        variant === "primary" && "border-evergreen bg-evergreen text-white shadow-evergreen/15 hover:bg-[#103f35]",
        variant === "secondary" && "border-ink/10 bg-paper text-ink hover:border-evergreen/30 hover:shadow-md",
        variant === "ghost" && "border-transparent bg-transparent text-ink/70 shadow-none hover:bg-ink/[0.05] hover:text-ink",
        variant === "danger" && "border-red-700 bg-red-700 text-white hover:bg-red-800",
        className,
      )}
      aria-busy={loading || undefined}
      disabled={disabled || loading}
      type={type}
      {...props}
    >
      {loading ? <LoaderCircle aria-hidden="true" className="animate-spin" size={16} /> : null}
      {children}
    </button>
  );
}
