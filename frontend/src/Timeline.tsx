import type { RunEvent } from "./api";
import { humanise } from "./ui";

interface Step {
  key: string;
  state: "working" | "done" | "warning" | "failed";
  title: string;
  detail?: string;
}

const TOOL_TITLE: Record<string, string> = {
  search_records: "Search records",
  get_record: "Read records",
  search_activity: "Read history",
  propose_update: "Save proposal",
};
const MARK = { working: "…", done: "✓", warning: "!", failed: "✕" };
const TONE = {
  working: "text-blue-800 motion-safe:animate-pulse", done: "text-emerald-700",
  warning: "text-amber-700", failed: "text-red-700",
};
const STATE_LABEL = { working: "In progress", done: "Done", warning: "Warning", failed: "Failed" };

const text = (value: unknown) => (typeof value === "string" ? value : "");

function duration(data: RunEvent["data"]): string {
  if (typeof data.duration_ms !== "number") return "";
  return data.duration_ms < 1000
    ? `${data.duration_ms} ms`
    : `${(data.duration_ms / 1000).toFixed(1)} s`;
}

function inputSummary(inputs: unknown): string {
  const values = (inputs ?? {}) as Record<string, unknown>;
  if (Array.isArray(values.record_numbers)) return values.record_numbers.join(", ");
  if (typeof values.record_number === "string") return values.record_number;
  return Object.entries(values)
    .filter(([name, value]) => name !== "limit" && value !== false && value !== null)
    .map(([name, value]) => (value === true ? humanise(name) : `${humanise(String(value))}`))
    .join(", ");
}

/** Merge start, retry and finish events of one tool call into a single line. */
export function toSteps(events: RunEvent[]): Step[] {
  const steps = new Map<string, Step>();
  for (const { seq, event_type, data } of events) {
    const tool = `tool-${data.step}`;
    const title = TOOL_TITLE[text(data.tool)] ?? text(data.tool);
    switch (event_type) {
      case "run_started":
        steps.set("start", {
          key: "start", state: "done",
          title: data.mode === "change"
            ? "Understood as a request to propose changes"
            : data.mode === "read" ? "Understood as read-only" : "Needs more detail",
          detail: text(data.note),
        });
        break;
      case "waiting_for_tools":
        steps.set("tools", {
          key: "tools", state: "working", title: "Starting the record service",
          detail: "It sleeps when unused. This can take about a minute.",
        });
        break;
      case "tools_ready":
        steps.set("tools", { key: "tools", state: "done", title: "Connected to the record service" });
        break;
      case "model_failed":
        steps.set(`model-${seq}`, {
          key: `model-${seq}`,
          state: typeof data.retry_in === "number" ? "warning" : "failed",
          title: "AI model",
          detail: typeof data.retry_in === "number"
            ? `${text(data.message)} Trying again in ${data.retry_in} s.`
            : text(data.message),
        });
        break;
      case "tool_refused":
        steps.set(tool, {
          key: tool, state: "warning",
          title: `Blocked: ${title}${data.record_number ? ` for ${data.record_number}` : ""}`,
          detail: text(data.message),
        });
        break;
      case "tool_started":
        steps.set(tool, {
          key: tool, state: "working", title: `${title}: ${inputSummary(data.inputs)}`,
        });
        break;
      case "tool_retried": {
        const step = steps.get(tool);
        if (step) step.detail = `${text(data.message)} Trying once more.`;
        break;
      }
      case "tool_finished": {
        const step = steps.get(tool);
        if (!step) break;
        step.state = data.ok ? "done" : data.uncertain ? "warning" : "failed";
        const retried = Number(data.attempts) > 1 ? ", after a retry" : "";
        step.detail = data.ok
          ? `${text(data.summary)}${retried} (${duration(data)})`
          : `${text(data.message)}${data.uncertain
            ? " It is unknown whether this was saved. Check the approval inbox." : ""}`;
        break;
      }
    }
  }
  return [...steps.values()];
}

export function Timeline({ events, running }: { events: RunEvent[]; running: boolean }) {
  const steps = toSteps(events);
  const busy = steps.some((step) => step.state === "working");
  return (
    <ol aria-label="Steps" aria-live="polite" className="text-sm">
      {steps.map((step) => (
        <li key={step.key} className="flex gap-2.5 pb-2 last:pb-0">
          <span aria-hidden className={`w-4 shrink-0 text-center font-semibold ${TONE[step.state]}`}>
            {MARK[step.state]}
          </span>
          <span className="min-w-0 break-words">
            <span className="sr-only">{STATE_LABEL[step.state]}: </span>
            {step.title}
            {step.detail && <span className="block text-slate-600">{step.detail}</span>}
          </span>
        </li>
      ))}
      {running && !busy && (
        <li className="flex gap-2.5 text-slate-600">
          <span aria-hidden className="w-4 shrink-0 text-center motion-safe:animate-pulse">…</span>Deciding the next step
        </li>
      )}
    </ol>
  );
}
