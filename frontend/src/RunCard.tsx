import { useCallback, useEffect, useState } from "react";
import { api, type Evidence, type Finding, type Proposal, type Run } from "./api";
import { ChangeLine } from "./Proposals";
import { Timeline } from "./Timeline";
import { Badge, errorMessage, formatDate, humanise, Notice, readableDates, type Tone } from "./ui";
import { useRunEvents } from "./useRunEvents";

const REASON: Record<Finding["reason_status"], { label: string; tone: Tone } | null> = {
  documented: { label: "Reason documented", tone: "good" },
  missing: { label: "No reason documented", tone: "warn" },
  contradictory: { label: "Conflicting reasons", tone: "warn" },
  not_applicable: null,
};

/** One question with its live steps, answer and proposals. */
export function RunCard({ run, refreshKey, onFinished, onReview, onEvidence, onRetry }: {
  run: Run;
  refreshKey: number;
  onFinished: () => void;
  onReview: (proposalId: string) => void;
  onEvidence: (evidence: Evidence) => void;
  onRetry: (question: string) => void;
}) {
  const running = run.status === "running";
  const [open, setOpen] = useState(running);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [error, setError] = useState("");

  const loadProposals = useCallback(async () => {
    try {
      setProposals((await api.run(run.id)).proposals);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, [run.id]);
  useEffect(() => { void loadProposals(); }, [loadProposals, run.status, refreshKey]);

  const waiting = proposals.filter((proposal) => proposal.status === "pending").length;

  return (
    <article aria-label={run.request_text}
      className={`scroll-mt-4 space-y-3 ${running ? "min-h-[65vh]" : ""}`}>
      <h3 className="border-t-2 border-ink pt-4 text-xl leading-snug font-semibold break-words">
        {run.request_text}
      </h3>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-4 text-sm">
          <button onClick={() => setOpen(!open)} aria-expanded={open}
            className="link">
            {open ? "Hide steps" : "Show steps"}
          </button>
          <Badge>{run.model_label}</Badge>
        </div>
        {/* Finished runs load their saved steps only when opened. */}
        {(open || running) && (
          <RunSteps run={run} running={running} visible={open} onFinished={onFinished} />
        )}
        {run.answer && (
          <Answer findings={run.answer.findings} summary={run.answer.summary}
            notices={run.answer.notices} onEvidence={onEvidence} />
        )}
        {run.status === "needs_clarification" && (
          <Notice tone="info">{run.outcome_message}</Notice>
        )}
        {(run.status === "failed" || run.status === "interrupted") && (
          <Notice tone="bad">
            {run.outcome_message}{" "}
            <button onClick={() => onRetry(run.request_text)} className="font-medium underline">
              Ask again
            </button>
          </Notice>
        )}
        {run.status === "completed" && run.answer && (
          <p className="text-sm font-medium">
            {run.answer.outcome}
            {waiting > 0 && ` ${waiting} still ${waiting === 1 ? "needs" : "need"} your decision.`}
          </p>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        {proposals.length > 0 && (
          <ul className="divide-y divide-slate-200 border-y border-slate-200">
            {proposals.map((proposal) => (
              <li key={proposal.id} className="flex flex-wrap items-center gap-3 py-2 sm:grid sm:grid-cols-[4.25rem_1fr_auto]">
                <span className="record-no">
                  {proposal.before_snapshot.record_number}
                </span>
                <span className="min-w-0 flex-1"><ChangeLine proposal={proposal} /></span>
                <button onClick={() => onReview(proposal.id)}
                  className="btn">
                  {proposal.status === "pending" ? "Review" : humanise(proposal.status)}
                  <span className="sr-only"> {proposal.before_snapshot.record_number}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </article>
  );
}

function RunSteps({ run, running, visible, onFinished }: {
  run: Run;
  running: boolean;
  visible: boolean;
  onFinished: () => void;
}) {
  const { events, connection } = useRunEvents(run.id, running, onFinished);
  if (!visible) return null;
  return (
    <>
      <Timeline events={events} running={running} />
      {running && connection !== "ok" && (
        <p role="status" className="text-sm text-amber-800">
          {connection === "polling"
            ? "Live updates are unavailable, so steps are refreshed every few seconds."
            : "Reconnecting. The investigation is still running."}
        </p>
      )}
    </>
  );
}

function Answer({ summary, findings, notices, onEvidence }: {
  summary: string;
  findings: Finding[];
  notices: string[];
  onEvidence: (evidence: Evidence) => void;
}) {
  return (
    <div className="space-y-3 text-sm">
      <p className="text-base">{readableDates(summary)}</p>
      {findings.length > 0 && <ul className="divide-y divide-slate-200 border-y border-slate-200">
        {findings.map((finding) => {
          const reason = REASON[finding.reason_status];
          return (
            <li key={finding.record_number} className="py-3 sm:grid sm:grid-cols-[5rem_1fr]">
              <span className="record-no">{finding.record_number}</span>
              <div className="space-y-1">
              <p className="flex flex-wrap items-baseline gap-x-3">
                <span className="font-semibold">{finding.title}</span>
                <span className="text-slate-600">due {formatDate(finding.due_date)}</span>
                {reason && <Badge tone={reason.tone}>{reason.label}</Badge>}
              </p>
              <p>{readableDates(finding.explanation)}</p>
              {finding.flags.map((flag) => (
                <p key={flag} className="text-amber-800">{flag}</p>
              ))}
              {finding.evidence.map((entry) => (
                <button key={entry.activity_id} onClick={() => onEvidence(entry)}
                  className="link mr-4">
                  {finding.reason_status === "missing" ? "Entry checked" : "Source found"}:{" "}
                  {entry.author}, {formatDate(entry.occurred_at.slice(0, 10))}
                </button>
              ))}
              </div>
            </li>
          );
        })}
      </ul>}
      {notices.length > 0 && (
        <Notice tone="warn">
          <ul className="space-y-1">{notices.map((notice) => <li key={notice}>{notice}</li>)}</ul>
        </Notice>
      )}
    </div>
  );
}
