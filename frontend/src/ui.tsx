import type { ReactNode } from "react";
import type { RunStatus } from "./api";

const TONES = {
  neutral: { text: "text-slate-600", box: "bg-slate-100" },
  info: { text: "text-blue-800", box: "bg-slate-100" },
  good: { text: "text-emerald-800", box: "bg-emerald-50 text-emerald-950" },
  warn: { text: "text-amber-800", box: "bg-signal/25" },
  bad: { text: "text-red-700", box: "bg-red-50 text-red-900" },
};
export type Tone = keyof typeof TONES;

export const RUN_STATUS_TONE: Record<RunStatus, Tone> = {
  running: "info", completed: "good", needs_clarification: "info", failed: "bad",
  interrupted: "warn",
};

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={`text-sm font-medium ${TONES[tone].text}`}>
      {children}
    </span>
  );
}

export function Notice({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={`px-4 py-3 text-sm ${TONES[tone].box}`}>
      {children}
    </div>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-base font-semibold">{title}</h3>
      {children}
    </section>
  );
}

export function PageTitle({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h2 className="text-3xl font-semibold">{title}</h2>
      <p className="mt-1 text-sm text-slate-600">{children}</p>
    </div>
  );
}

export function Logo() {
  return (
    <span className="flex items-center gap-2.5 font-head text-xl font-semibold">
      <svg viewBox="0 0 24 24" aria-hidden className="size-7">
        <path d="M12 1.5 21 5v6.5c0 5.3-3.7 9.3-9 11-5.3-1.7-9-5.7-9-11V5z" fill="#1b1e1f" />
        <path d="m7.7 12 3 3 5.6-6" fill="none" stroke="#f7b718" strokeWidth="2.4"
          strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      QualiGuard
    </span>
  );
}

/** "pending_verification" becomes "Pending verification". */
export function humanise(value: string): string {
  const words = value.replaceAll("_", " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Dates are calendar days, so format them without any timezone shift. */
export function formatDate(value: string): string {
  return new Date(`${value}T00:00:00Z`).toLocaleDateString("en-GB", {
    day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  });
}

/** The model writes dates as 2026-12-13. Show them like every other date on the page. */
export function readableDates(text: string): string {
  return text.replace(/\b\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b/g, (date) => formatDate(date));
}

export function formatTime(value: string): string {
  return new Date(value).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}
