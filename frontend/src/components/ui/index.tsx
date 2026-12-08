import React from "react";
import { cn } from "@/lib/utils";
import { AlertTriangle, Loader2 } from "lucide-react";

export function Card({ title, subtitle, actions, className, children, bodyClass }: {
  title?: React.ReactNode; subtitle?: React.ReactNode; actions?: React.ReactNode; className?: string; children?: React.ReactNode; bodyClass?: string;
}) {
  return (
    <section className={cn("panel", className)}>
      {(title || actions) && (
        <div className="panel-h">
          <div>
            {title && <h3 className="text-sm font-semibold tracking-tight text-slate-900 dark:text-slate-100">{title}</h3>}
            {subtitle && <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className={cn("p-4", bodyClass)}>{children}</div>
    </section>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "outline" | "danger"; size?: "sm" | "md"; loading?: boolean };
export function Button({ variant = "outline", size = "md", loading, className, children, disabled, ...p }: BtnProps) {
  const v = {
    primary: "bg-signal text-ink-950 hover:bg-signal-dim font-semibold",
    outline: "border border-slate-300 dark:border-ink-600 hover:bg-slate-100 dark:hover:bg-ink-800",
    ghost: "hover:bg-slate-100 dark:hover:bg-ink-800",
    danger: "border border-rosex/40 text-rosex hover:bg-rosex/10",
  }[variant];
  return (
    <button
      {...p}
      disabled={disabled || loading}
      className={cn("inline-flex items-center gap-1.5 rounded-md transition disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "px-2.5 py-1 text-xs" : "px-3.5 py-1.5 text-sm", v, className)}
    >
      {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
      {children}
    </button>
  );
}

export function Badge({ children, tone = "slate", className }: { children: React.ReactNode; tone?: "slate" | "signal" | "amber" | "rose" | "violet" | "blue"; className?: string }) {
  const t = {
    slate: "bg-slate-100 text-slate-600 dark:bg-ink-800 dark:text-slate-300 border-slate-200 dark:border-ink-600",
    signal: "bg-signal/10 text-teal-700 dark:text-signal border-signal/30",
    amber: "bg-amber-400/10 text-amber-700 dark:text-amberx border-amber-400/30",
    rose: "bg-rose-400/10 text-rose-700 dark:text-rosex border-rose-400/30",
    violet: "bg-violet-400/10 text-violet-700 dark:text-violet-300 border-violet-400/30",
    blue: "bg-sky-400/10 text-sky-700 dark:text-sky-300 border-sky-400/30",
  }[tone];
  return <span className={cn("inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium", t, className)}>{children}</span>;
}

export function MockBadge() {
  return <Badge tone="amber">MOCK</Badge>;
}

export function Stat({ label, value, hint, icon }: { label: string; value: React.ReactNode; hint?: React.ReactNode; icon?: React.ReactNode }) {
  return (
    <div className="panel relative overflow-hidden p-4">
      <div className="flex items-center justify-between">
        <span className="label">{label}</span>
        <span className="text-slate-400 dark:text-slate-500">{icon}</span>
      </div>
      <div className="num mt-2 text-2xl font-semibold text-slate-900 dark:text-slate-50">{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">{hint}</div>}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="grid-bg flex flex-col items-center justify-center rounded-lg border border-dashed border-slate-300 px-6 py-10 text-center dark:border-ink-600">
      <div className="text-sm font-medium text-slate-700 dark:text-slate-200">{title}</div>
      {children && <div className="mt-1 max-w-md text-xs text-slate-500 dark:text-slate-400">{children}</div>}
    </div>
  );
}

export function ErrorNote({ error }: { error?: string | null }) {
  if (!error) return null;
  return (
    <div className="flex items-start gap-2 rounded-md border border-rosex/30 bg-rosex/5 px-3 py-2 text-xs text-rose-700 dark:text-rosex">
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span>{error}</span>
    </div>
  );
}

export function Progress({ value, className }: { value: number; className?: string }) {
  return (
    <div className={cn("h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-ink-700", className)}>
      <div className="h-full rounded-full bg-signal transition-all" style={{ width: `${Math.max(0, Math.min(100, value * 100))}%` }} />
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      <div className="mt-1">{children}</div>
      {hint && <span className="mt-1 block text-[11px] text-slate-500">{hint}</span>}
    </label>
  );
}

export function Select({ value, onChange, options, className }: { value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; className?: string }) {
  return (
    <select className={cn("input", className)} value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map((o) => (
        <option key={o.value} value={o.value}>{o.label}</option>
      ))}
    </select>
  );
}

export function Chip({ active, onClick, children }: { active?: boolean; onClick?: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn("rounded-full border px-2.5 py-1 text-xs transition",
        active ? "border-signal/50 bg-signal/10 text-teal-700 dark:text-signal" : "border-slate-300 text-slate-500 hover:border-slate-400 dark:border-ink-600 dark:text-slate-400")}
    >
      {children}
    </button>
  );
}

export function PageHeader({ eyebrow, title, children, actions }: { eyebrow: string; title: string; children?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <div className="num text-[11px] uppercase tracking-[0.18em] text-teal-600 dark:text-signal">{eyebrow}</div>
        <h1 className="mt-1 text-xl sm:text-2xl font-semibold tracking-tight text-slate-900 dark:text-white">{title}</h1>
        {children && <p className="mt-1.5 max-w-3xl text-sm text-slate-500 dark:text-slate-400">{children}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Table({ head, children, className }: { head: React.ReactNode[]; children: React.ReactNode; className?: string }) {
  return (
    <div className={cn("overflow-x-auto", className)}>
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-left dark:border-ink-700">
            {head.map((h, i) => (
              <th key={i} className="label whitespace-nowrap px-3 py-2 font-medium">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 dark:divide-ink-800">{children}</tbody>
      </table>
    </div>
  );
}

export function Spinner() {
  return <Loader2 className="h-4 w-4 animate-spin text-slate-400" />;
}
