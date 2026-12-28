import { useCallback, useEffect, useState } from "react";
import { api, type AuditEntry, type Run, type RunAudit, type RunEvent } from "./api";
import { ChangeLine, displayValue, ProposalTags } from "./Proposals";
import { Timeline } from "./Timeline";
import {
  Badge, errorMessage, formatDate, formatTime, humanise, Notice, PageTitle, RUN_STATUS_TONE, Section,
} from "./ui";

/** History rebuilt from saved rows. Opening it never calls the AI model or a tool. */
export function Audit() {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.runs().then((items) => setRuns(items.reverse()))
      .catch((failure) => setError(errorMessage(failure)));
  }, []);

  const item = "row p-3 text-sm";
  return (
    <div className="space-y-5">
      <PageTitle title="Audit">See how each answer was reached and what really changed.</PageTitle>
      <div className="grid gap-4 lg:grid-cols-[1fr_2fr]">
        <nav aria-label="Audit" className="card self-start overflow-hidden">
          <button onClick={() => setSelected(null)} aria-current={selected === null || undefined}
            className={`${item} font-medium`}>
            All changes and decisions
          </button>
          <h2 className="border-y border-slate-200 bg-slate-50 px-4 py-3 text-sm font-semibold text-ink">Investigations</h2>
          <ul className="max-h-[32rem] divide-y divide-slate-200 overflow-y-auto">
            {runs?.map((run) => (
              <li key={run.id}>
                <button onClick={() => setSelected(run.id)}
                  aria-current={selected === run.id || undefined}
                  className={item}>
                  <span className="block break-words">{run.request_text}</span>
                  <span className="mt-1 flex flex-wrap items-center gap-2 text-slate-600">
                    <Badge tone={RUN_STATUS_TONE[run.status]}>{humanise(run.status)}</Badge>
                    {formatTime(run.created_at)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {runs?.length === 0 && (
            <p className="p-3 text-sm text-slate-600">No investigations yet.</p>
          )}
          {!runs && !error && <p className="p-3 text-sm text-slate-600">Loading…</p>}
          {error && <Notice tone="bad">{error}</Notice>}
        </nav>
        <div className="min-w-0 card self-start p-5">
          {selected ? <Reconstruction key={selected} runId={selected} /> : <EventLog />}
        </div>
    </div>
    </div>
  );
}

const PAGE = 50;

function EventLog() {
  const [events, setEvents] = useState<AuditEntry[] | null>(null);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (before?: number) => {
    setBusy(true);
    setError("");
    try {
      const page = await api.audit(before);
      setEvents((known) => (before ? [...(known ?? []), ...page] : page));
      setMore(page.length === PAGE);
    } catch (failure) {
      setError(errorMessage(failure));
    }
    setBusy(false);
  }, []);
  useEffect(() => { void load(); }, [load]);

  return (
    <Section title="All changes and decisions, newest first">
      <p className="text-sm text-slate-600">
        The application can add to this log but cannot edit or delete it.
      </p>
      {events && <AuditTable events={events} />}
      {!events && !error && <p className="text-sm text-slate-600">Loading…</p>}
      {error && <Notice tone="bad">{error}</Notice>}
      {more && (
        <button disabled={busy} onClick={() => load(events?.[events.length - 1]?.id)}
          className="btn">
          Show older
        </button>
      )}
    </Section>
  );
}

function AuditTable({ events }: { events: AuditEntry[] }) {
  const cell = "border-t border-slate-200 py-2 pr-3 align-top";
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Audit events">
      <table className="w-full min-w-[36rem] text-left text-sm">
        <thead className="text-slate-600">
          <tr>
            {["When", "What happened", "Record", "By", "Database role"].map((name) => (
              <th key={name} className="py-1 pr-3 font-medium">{name}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {events.map((event) => (
            <tr key={event.id}>
              <td className={`${cell} whitespace-nowrap`}>{formatTime(event.occurred_at)}</td>
              <td className={cell}>{describe(event)}</td>
              <td className={`${cell} font-mono`}>{event.record_number}</td>
              <td className={cell}>{event.actor_type === "agent" ? "Agent" : "Reviewer"}</td>
              <td className={`${cell} font-mono text-xs leading-5`}>{event.db_role}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function describe({ event_type, data }: AuditEntry): string {
  switch (event_type) {
    case "WORKSPACE_CREATED": return "Workspace created";
    case "PROPOSAL_CREATED": return `Proposal saved against version ${data.base_version}`;
    case "PROPOSAL_APPLIED":
      return `Change applied, version ${data.version_before} to ${data.version_after}`
        + (data.justification ? `. Justification: ${data.justification}` : "");
    case "PROPOSAL_REJECTED": return "Proposal rejected, record unchanged";
    case "PROPOSAL_STALE":
      return `Proposal stale: written for version ${data.base_version}, `
        + `record was at version ${data.current_version}`;
    case "DECISION_ATTEMPTED":
      return `${humanise(String(data.decision))} requested: `
        + `${humanise(String(data.outcome)).toLowerCase()}${data.replayed ? " (repeat)" : ""}`;
    default: return humanise(event_type);
  }
}

function Reconstruction({ runId }: { runId: string }) {
  const [audit, setAudit] = useState<RunAudit | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.runAudit(runId).then(setAudit).catch((failure) => setError(errorMessage(failure)));
  }, [runId]);

  if (!audit) {
    return error
      ? <Notice tone="bad">{error}</Notice>
      : <p className="text-sm text-slate-600">Loading…</p>;
  }
  const { run, events, proposals, changes } = audit;
  const tokens = events.reduce((sum, { data }) => sum + (Number(data.tokens) || 0), 0);
  return (
    <article aria-label="Investigation history" className="space-y-6">
      <header className="space-y-1">
        <h2 className="text-lg font-semibold break-words">{run.request_text}</h2>
        <p className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
          <Badge tone={RUN_STATUS_TONE[run.status]}>{humanise(run.status)}</Badge>
          <Badge>{run.model_label}</Badge>
          {formatTime(run.created_at)}
          {tokens > 0 && <span>{tokens.toLocaleString("en-GB")} tokens</span>}
        </p>
        <p className="text-sm text-slate-600">
          Rebuilt from saved events. The AI model was not called again.
        </p>
      </header>

      <Section title="What the agent did">
        <Timeline events={events} running={run.status === "running"} />
        <RawEvents events={events} />
      </Section>

      {run.answer && run.answer.findings.length > 0 && (
        <Section title="Evidence it used">
          <ul className="space-y-3 text-sm">
            {run.answer.findings.map((finding) => (
              <li key={finding.record_number} className="border-l-2 border-slate-300 pl-3">
                <p>
                  <span className="record-no">{finding.record_number}</span>{" "}
                  {finding.explanation}
                </p>
                {finding.evidence.map((entry) => (
                  <blockquote key={entry.activity_id} className="mt-1 text-slate-600">
                    “{entry.text}” {entry.author}, {formatDate(entry.occurred_at.slice(0, 10))}
                  </blockquote>
                ))}
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Proposals">
        {proposals.length === 0 && <p className="text-sm text-slate-600">None were saved.</p>}
        <ul className="divide-y divide-slate-200">
          {proposals.map((proposal) => (
            <li key={proposal.id} className="space-y-1 py-2">
              <ProposalTags proposal={proposal} />
              <ChangeLine proposal={proposal} />
            </li>
          ))}
        </ul>
      </Section>

      <Section title="What actually changed">
        {changes.length === 0
          ? <p className="text-sm text-slate-600">No record was changed.</p>
          : (
            <ul className="space-y-1 text-sm">
              {changes.map((change) => {
                const field = change.kind.replace("_change", "") as "due_date" | "owner" | "status";
                return (
                  <li key={`${change.record_number}-${change.kind}`}>
                    <span className="record-no">{change.record_number}</span>{" "}
                    {humanise(field)}: {displayValue(field, change.old_value ?? "")} to{" "}
                    <strong className="font-medium">
                      {displayValue(field, change.new_value ?? "")}
                    </strong>, approved by {change.author} on {formatTime(change.occurred_at)}
                  </li>
                );
              })}
            </ul>
          )}
      </Section>

      {audit.audit.length > 0 && (
        <Section title="Audit log for this investigation"><AuditTable events={audit.audit} /></Section>
      )}
    </article>
  );
}

function RawEvents({ events }: { events: RunEvent[] }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-blue-800">
        Show all {events.length} saved events
      </summary>
      <ol className="mt-2 max-h-96 space-y-2 overflow-y-auto">
        {events.map((event) => (
          <li key={event.seq} className="border-t border-slate-200 pt-2">
            <p className="text-slate-600">
              {event.seq}. {humanise(event.event_type)}, {formatTime(event.created_at)}
            </p>
            <pre className="font-mono text-xs break-all whitespace-pre-wrap">
              {JSON.stringify(event.data)}
            </pre>
          </li>
        ))}
      </ol>
    </details>
  );
}
