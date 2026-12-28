import { useCallback, useEffect, useState } from "react";
import {
  api, type AuditEvent, type FieldName, type FixtureScenario, type Proposal,
  type ProposalDetail, type ProposalStatus, type QualityRecord,
} from "./api";
import { ActivityList } from "./Records";
import {
  Badge, errorMessage, formatDate, formatTime, humanise, Notice, Section, type Tone,
} from "./ui";

const STATUS_TONE: Record<ProposalStatus, Tone> = {
  pending: "info", applied: "good", rejected: "neutral", stale: "warn",
};
const FIELD_LABEL: Record<FieldName, string> = {
  due_date: "Due date", owner: "Owner", status: "Status",
};

export function displayValue(field: FieldName, value: string): string {
  if (field === "due_date") return formatDate(value);
  return field === "status" ? humanise(value) : value;
}

/** Saved proposals, pending first. Selecting one opens it for review. */
export function Inbox({ proposals, selected, onSelect }: {
  proposals: Proposal[] | null;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const [showDecided, setShowDecided] = useState(false);
  const pending = proposals?.filter((proposal) => proposal.status === "pending") ?? [];
  const decided = proposals?.filter((proposal) => proposal.status !== "pending") ?? [];

  return (
    <section aria-label="Approval inbox"
      className="card">
      <h2 className="panel-title">
        Waiting for your decision ({pending.length})
      </h2>
      {!proposals && <p className="px-4 py-3 text-sm text-slate-600">Loading proposals…</p>}
      {proposals && pending.length === 0 && (
        <p className="px-4 py-3 text-sm text-slate-600">
          Nothing is waiting. Changes the agent proposes appear here, with the old and new values.
        </p>
      )}
      <ProposalList items={pending} selected={selected} onSelect={onSelect} />
      {decided.length > 0 && (
        <button onClick={() => setShowDecided(!showDecided)} aria-expanded={showDecided}
          className="w-full border-t border-slate-200 px-4 py-3 text-left text-sm text-blue-800 hover:bg-slate-50">
          {showDecided ? "Hide" : "Show"} decided ({decided.length})
        </button>
      )}
      {showDecided && <ProposalList items={decided} selected={selected} onSelect={onSelect} />}
    </section>
  );
}

function ProposalList({ items, selected, onSelect }: {
  items: Proposal[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <ul className="max-h-96 divide-y divide-slate-200 overflow-y-auto">
      {items.map((proposal) => (
        <li key={proposal.id}>
          <button onClick={() => onSelect(proposal.id)}
            aria-current={selected === proposal.id || undefined}
            className={"row space-y-0.5 px-4 py-3"}>
            <ProposalTags proposal={proposal} withTitle />
            <ChangeLine proposal={proposal} />
          </button>
        </li>
      ))}
    </ul>
  );
}

export function ProposalTags({ proposal, withTitle = false }: {
  proposal: Proposal;
  withTitle?: boolean;
}) {
  return (
    <span className="flex flex-wrap items-baseline gap-x-3 text-sm">
      <span className="record-no">{proposal.before_snapshot.record_number}</span>
      {withTitle && <span className="font-semibold">{proposal.before_snapshot.title}</span>}
      {/* The inbox heading already says that its first list is waiting. */}
      {!(withTitle && proposal.status === "pending") && (
        <Badge tone={STATUS_TONE[proposal.status]}>{humanise(proposal.status)}</Badge>
      )}
      {proposal.requires_justification && proposal.status === "pending" && (
        <Badge tone="warn">Needs justification</Badge>
      )}
      {proposal.origin === "fixture" && <Badge>Local fixture</Badge>}
    </span>
  );
}

/** "Due date: 14 Dec 2026 to 15 Jan 2027" */
export function ChangeLine({ proposal }: { proposal: Proposal }) {
  return (
    <span className="block text-sm">
      {(Object.keys(proposal.changes) as FieldName[]).map((field) => {
        const change = proposal.changes[field]!;
        return (
          <span key={field} className="block">
            {FIELD_LABEL[field]}:{" "}
            <del className="text-slate-500 decoration-slate-400">{displayValue(field, change.before)}</del> to{" "}
            <ins className="font-semibold text-emerald-800 no-underline">{displayValue(field, change.after)}</ins>
          </span>
        );
      })}
    </span>
  );
}

export function FixturePanel({ onCreated }: { onCreated: (id: string) => void }) {
  const [scenarios, setScenarios] = useState<FixtureScenario[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.fixtures().then(setScenarios).catch((failure) => setError(errorMessage(failure)));
  }, []);

  async function create(key: string) {
    setBusy(true);
    setError("");
    try {
      const { proposal_ids } = await api.createFixture(key);
      if (proposal_ids[0]) onCreated(proposal_ids[0]);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-2 bg-slate-50 p-4">
      <h2 className="text-sm font-semibold">Local fixtures</h2>
      <p className="text-sm text-slate-600">
        Test proposals for local use. They stand in for the agent and are not available in
        production.
      </p>
      <div className="flex flex-wrap gap-2">
        {scenarios.map((scenario) => (
          <button key={scenario.key} disabled={busy} onClick={() => create(scenario.key)}
            className="btn">
            {scenario.label}
          </button>
        ))}
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
    </section>
  );
}

export function Review({ proposalId, onLoaded, onDecided, onAskAgain }: {
  proposalId: string;
  onLoaded: () => void;
  onDecided: () => Promise<void>;
  onAskAgain: (question: string) => void;
}) {
  const [detail, setDetail] = useState<ProposalDetail | null>(null);
  const [justification, setJustification] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setDetail(await api.proposal(proposalId));
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, [proposalId]);
  useEffect(() => { void load(); }, [load]);
  const loaded = detail !== null;
  useEffect(() => { if (loaded) onLoaded(); }, [loaded]);

  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    setError("");
    try {
      await api.decide(proposalId, decision, justification);
    } catch (failure) {
      setError(errorMessage(failure));
    }
    // Always show what the database holds, whether the call succeeded or not.
    await Promise.all([load(), onDecided()]);
    setBusy(false);
  }

  if (!detail) {
    return error
      ? <Notice tone="bad">{error}</Notice>
      : <p className="text-sm text-slate-600">Loading proposal…</p>;
  }

  const { proposal, current, evidence, audit } = detail;
  const pending = proposal.status === "pending";
  const outdated = pending && current.version !== proposal.base_version;
  const showConflict = outdated || proposal.status === "stale";

  return (
    <article className="space-y-5">
      <header className="space-y-1">
        <ProposalTags proposal={proposal} />
        <h2 className="text-2xl leading-tight font-semibold">{proposal.before_snapshot.title}</h2>
        <p className="text-sm text-slate-600">
          Written against version {proposal.base_version}. The record is now at version{" "}
          {current.version}.
        </p>
      </header>

      <Section title={proposal.status === "applied" ? "Applied change" : "Proposed change"}>
        <DiffTable proposal={proposal} current={showConflict ? current : null} />
      </Section>

      <Section title="Reason given">
        <p className="text-sm">{proposal.reason}</p>
      </Section>
      {proposal.warnings.length > 0 && (
        <Section title="Check before approving">
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {proposal.warnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>
        </Section>
      )}
      {evidence.length > 0 && (
        <Section title="Linked evidence"><ActivityList items={evidence} /></Section>
      )}

      {outdated && (
        <Notice tone="warn">
          The record has changed since this was written. Approving will not overwrite the newer
          values. The proposal will be marked stale instead.
        </Notice>
      )}
      {error && <Notice tone="bad">{error}</Notice>}

      {pending ? (
        <div className="space-y-3">
          <label className="block text-sm font-medium">
            Justification{" "}
            {proposal.requires_justification
              ? "(required to approve, at least 10 characters)"
              : "(optional)"}
            <textarea value={justification} rows={2} maxLength={1000}
              onChange={(event) => setJustification(event.target.value)}
              className="field mt-1 w-full font-normal" />
          </label>
          <div className="flex gap-3">
            <button disabled={busy} onClick={() => decide("approve")}
              className="flex-1 bg-emerald-800 px-4 py-2.5 font-semibold text-white hover:bg-emerald-900 disabled:opacity-40">
              Approve
            </button>
            <button disabled={busy} onClick={() => decide("reject")}
              className="flex-1 border border-red-700 px-4 py-2.5 font-semibold text-red-700 hover:bg-red-50 disabled:opacity-40">
              Reject
            </button>
          </div>
        </div>
      ) : (
        <Outcome proposal={proposal} />
      )}
      {showConflict && (
        <div className="space-y-2 text-sm">
          <p>
            This proposal cannot be reused. A new one needs a fresh read of the record and a new
            decision from you.
          </p>
          <button onClick={() => onAskAgain(askAgainText(proposal))}
            className="btn">
            Write a new request
          </button>
        </div>
      )}

      <Section title="Audit trail"><AuditTrail events={audit} /></Section>
    </article>
  );
}

function DiffTable({ proposal, current }: { proposal: Proposal; current: QualityRecord | null }) {
  const cell = "border-t border-slate-200 py-2 pr-3 align-top";
  // On a conflict, also show fields that someone else changed in the meantime.
  const fields = (Object.keys(FIELD_LABEL) as FieldName[]).filter(
    (field) => proposal.changes[field]
      || (current && current[field] !== proposal.before_snapshot[field]),
  );
  return (
    <table className="w-full text-left text-sm">
      <thead className="text-slate-600">
        <tr>
          <th className="py-1 font-medium">Field</th>
          <th className="py-1 font-medium">{current ? "Original" : "Before"}</th>
          {current && <th className="py-1 font-medium">Current</th>}
          <th className="py-1 font-medium">{current ? "Proposed" : "After"}</th>
        </tr>
      </thead>
      <tbody>
        {fields.map((field) => {
          const before = proposal.before_snapshot[field];
          const after = proposal.changes[field]?.after;
          return (
            <tr key={field}>
              <th scope="row" className={`${cell} font-medium`}>{FIELD_LABEL[field]}</th>
              <td className={cell}>
                {current
                  ? displayValue(field, before)
                  : <del className="text-slate-500">{displayValue(field, before)}</del>}
              </td>
              {current && (
                <td className={cell}>
                  <span className={current[field] !== before ? "bg-signal/40 font-semibold" : ""}>
                    {displayValue(field, current[field])}
                  </span>
                </td>
              )}
              <td className={cell}>
                {after
                  ? (
                    <ins className="font-semibold text-emerald-800 no-underline">
                      {displayValue(field, after)}
                    </ins>
                  )
                  : "No change"}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** A complete request the user can edit and send. Nothing is sent automatically. */
function askAgainText(proposal: Proposal): string {
  const number = proposal.before_snapshot.record_number;
  const { due_date, owner, status } = proposal.changes;
  if (due_date) return `Move the due date of ${number} to ${due_date.after}`;
  if (owner) return `Change the owner of ${number} to ${owner.after}`;
  return `Change the status of ${number} to ${status?.after.replaceAll("_", " ")}`;
}

function Outcome({ proposal }: { proposal: Proposal }) {
  const when = proposal.decided_at ? formatTime(proposal.decided_at) : "";
  return (
    <Notice tone={STATUS_TONE[proposal.status]}>
      {proposal.status === "applied" &&
        `Applied on ${when}. The record moved to version ${proposal.resulting_version}.`}
      {proposal.status === "rejected" && `Rejected on ${when}. The record was not changed.`}
      {proposal.status === "stale" &&
        `Marked stale on ${when}. The record had already moved to version ${
          proposal.conflicting_version}, so nothing was overwritten.`}
      {proposal.decision_justification && ` Justification: ${proposal.decision_justification}`}
    </Notice>
  );
}

function AuditTrail({ events }: { events: AuditEvent[] }) {
  return (
    <ol className="space-y-1 text-sm">
      {events.map((event) => (
        <li key={event.id} className="flex flex-wrap gap-x-3">
          <span className="text-slate-600">{formatTime(event.occurred_at)}</span>
          <span>
            {humanise(event.event_type)}
            {event.event_type === "DECISION_ATTEMPTED" &&
              ` (${event.data.decision}: ${humanise(String(event.data.outcome)).toLowerCase()}${
                event.data.replayed ? ", repeat" : ""})`}
          </span>
          <span className="font-mono text-xs leading-5 text-slate-600">{event.db_role}</span>
        </li>
      ))}
    </ol>
  );
}
