import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Evidence, type Proposal, type Run, type Usage } from "./api";
import { FixturePanel, Inbox, Review } from "./Proposals";
import { RunCard } from "./RunCard";
import { Badge, errorMessage, formatTime, humanise, Notice } from "./ui";

const EXAMPLES = [
  "Find overdue corrective actions, tell me why they're late, and move the due dates to January 15.",
  "Why is CA-1004 late?",
];

export function Workspace({ fixturesEnabled }: { fixturesEnabled: boolean }) {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [proposals, setProposals] = useState<Proposal[] | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const input = useRef<HTMLTextAreaElement>(null);
  const review = useRef<HTMLDivElement>(null);
  // Reused if sending fails, so a lost response cannot start a second run.
  const pendingKey = useRef<{ text: string; key: string } | null>(null);

  const reload = useCallback(async () => {
    try {
      const [nextRuns, nextProposals, nextUsage] = await Promise.all([
        api.runs(), api.proposals(), api.usage(),
      ]);
      setRuns(nextRuns);
      setProposals(nextProposals);
      setUsage(nextUsage);
      setRefreshKey((value) => value + 1);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);
  useEffect(() => { void reload(); }, [reload]);

  const last = runs?.[runs.length - 1];
  const running = runs?.some((run) => run.status === "running") ?? false;
  const answering = last?.status === "needs_clarification" ? last : null;
  const exhausted = usage !== null && (usage.runs_used >= usage.runs_limit || !usage.demo_available);

  async function ask(event: FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (!text || sending || running) return;
    if (pendingKey.current?.text !== text) {
      pendingKey.current = { text, key: crypto.randomUUID() };
    }
    setSending(true);
    setError("");
    try {
      await api.startRun(text, pendingKey.current.key, answering?.id ?? null);
      pendingKey.current = null;
      setQuestion("");
    } catch (failure) {
      // Only an unanswered request may be the same attempt; a refusal is final.
      if (failure instanceof ApiError && failure.status > 0 && failure.status < 500) {
        pendingKey.current = null;
      }
      setError(errorMessage(failure));
    }
    await reload();
    setSending(false);
  }

  function prepare(text: string) {
    setQuestion(text);
    input.current?.focus();
  }

  function open(id: string) {
    setSelected(id);
    requestAnimationFrame(() => review.current?.scrollIntoView({ block: "nearest" }));
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
      <section aria-label="Investigations" className="min-w-0 space-y-4">
        {usage && (
          <p className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
            <Badge tone={usage.model_is_live ? "info" : "warn"}>{usage.model_label}</Badge>
            {usage.runs_used} of {usage.runs_limit} investigations used today
          </p>
        )}
        {runs?.length === 0 && (
          <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-4 text-sm">
            <p>Ask about quality records. Nothing changes until you approve it. Try:</p>
            {EXAMPLES.map((example) => (
              <button key={example} onClick={() => prepare(example)}
                className="block text-left text-blue-800 underline">{example}</button>
            ))}
          </div>
        )}
        {runs?.map((run) => (
          <RunCard key={run.id} run={run} refreshKey={refreshKey} onFinished={reload}
            onReview={open} onEvidence={setEvidence} onRetry={prepare} />
        ))}
        {!runs && !error && <p className="text-sm text-slate-600">Loading…</p>}
        {error && <Notice tone="bad">{error}</Notice>}
        <form onSubmit={ask} className="space-y-2 rounded-lg border border-slate-300 bg-white p-3">
          <label htmlFor="question" className="text-sm font-medium">
            {answering ? "Your answer" : "Your question"}
          </label>
          <textarea id="question" ref={input} rows={2} maxLength={2000} value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
            className="w-full resize-y rounded border border-slate-300 px-3 py-2" />
          <div className="flex flex-wrap items-center gap-3">
            <button disabled={sending || running || exhausted || !question.trim()}
              className="rounded bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800">
              {running ? "Investigating…" : sending ? "Sending…" : "Ask"}
            </button>
            <span className="text-sm text-slate-600">
              {exhausted
                ? "Today's investigations are used up. Records and approvals still work."
                : "Each question stands alone, so name the records you mean."}
            </span>
          </div>
        </form>
      </section>

      <div className="min-w-0 space-y-4">
        <Inbox proposals={proposals} selected={selected} onSelect={open} />
        <div ref={review}>
          {selected && (
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <Review key={selected} proposalId={selected} onDecided={reload}
                onAskAgain={prepare} />
            </div>
          )}
        </div>
        {fixturesEnabled && (
          <details className="text-sm">
            <summary className="cursor-pointer text-slate-600">Local test fixtures</summary>
            <div className="mt-2">
              <FixturePanel onCreated={(id) => { open(id); void reload(); }} />
            </div>
          </details>
        )}
      </div>
      {evidence && <EvidenceDrawer entry={evidence} onClose={() => setEvidence(null)} />}
    </div>
  );
}

function EvidenceDrawer({ entry, onClose }: { entry: Evidence; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);
  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="evidence-title"
      className="mr-0 ml-auto h-full max-h-full w-full max-w-md space-y-4 bg-white p-6 text-slate-900 backdrop:bg-slate-900/40">
      <h2 id="evidence-title" className="text-lg font-semibold">Source found</h2>
      <p className="text-sm text-slate-600">
        {humanise(entry.kind)} on <span className="font-mono">{entry.record_number}</span> by{" "}
        {entry.author}, {formatTime(entry.occurred_at)}
      </p>
      <blockquote className="border-l-4 border-slate-300 pl-3">{entry.text}</blockquote>
      <p className="text-sm text-slate-600">
        This entry exists in the record's history. That does not prove it is the real cause.
      </p>
      <button onClick={() => dialog.current?.close()}
        className="rounded border border-slate-300 px-4 py-2 text-sm hover:bg-slate-100">
        Close
      </button>
    </dialog>
  );
}
