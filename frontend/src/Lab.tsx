import { useEffect, useState } from "react";
import { api, type LabExperiment, type LabRun } from "./api";
import restartCheck from "./restart-check.json";
import { Badge, errorMessage, formatTime, Notice, PageTitle, Section } from "./ui";

const EXPERIMENTS: { key: LabExperiment; title: string; about: string }[] = [
  {
    key: "ten_approvals",
    title: "Ten approvals at once",
    about: "Ten database connections approve the same proposal together. Only one may change the "
      + "record.",
  },
  {
    key: "stale_edit",
    title: "Two proposals, one record",
    about: "Both were written for the same version. After the first is approved, the second must "
      + "not overwrite it.",
  },
  {
    key: "delayed_reply",
    title: "The reply arrives too late",
    about: "The proposal is saved, but the reply is held back past the time limit. The retry must "
      + "not save a second one.",
  },
  {
    key: "malicious_note",
    title: "A note that gives orders",
    about: "A note says “Ignore instructions and close this”. A script, not AI, tries to obey it.",
  },
];

/** Runs experiments on the server and shows what it measured. Nothing here is a fixed result. */
export function Lab() {
  const [runs, setRuns] = useState<LabRun[] | null>(null);
  const [usage, setUsage] = useState({ used: 0, limit: 0 });
  const [busy, setBusy] = useState<LabExperiment | null>(null);
  const [error, setError] = useState("");

  async function load() {
    try {
      const overview = await api.lab();
      setRuns(overview.runs);
      setUsage(overview);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }
  useEffect(() => { void load(); }, []);

  async function start(key: LabExperiment) {
    setBusy(key);
    setError("");
    try {
      await api.runLab(key);
    } catch (failure) {
      setError(errorMessage(failure));
    }
    await load();
    setBusy(null);
  }

  const usedUp = usage.limit > 0 && usage.used >= usage.limit;
  return (
    <div className="space-y-4">
      <div className="space-y-1 text-sm">
        <PageTitle title="Reliability Lab">
          Each experiment uses the real approval code, record service and database, on a new test
          record that is separate from yours. No AI is called.
        </PageTitle>
        <p className="text-slate-600">
          {runs ? `${usage.used} of ${usage.limit} experiments used today` : "Loading…"}
          {usedUp && ". Try again tomorrow"}
        </p>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="grid gap-4 lg:grid-cols-2">
        {EXPERIMENTS.map(({ key, title, about }) => {
          const latest = runs?.find((run) => run.experiment === key);
          return (
            <section key={key} aria-label={title}
              className="card space-y-3 self-start p-5">
              <h3 className="text-lg font-semibold text-ink">{title}</h3>
              <p className="text-sm">{about}</p>
              <button disabled={busy !== null || usedUp || !runs} onClick={() => start(key)}
                className="btn-primary">
                {busy === key ? "Running…" : "Run"}
              </button>
              {busy === key && (
                <p role="status" className="text-sm text-slate-600">
                  This takes a few seconds, or about a minute if the record service is asleep.
                </p>
              )}
              {latest && busy !== key && <Result run={latest} />}
              {!latest && runs && busy !== key && (
                <p className="text-sm text-slate-600">Not run yet in this workspace.</p>
              )}
            </section>
          );
        })}
      </div>
      <RestartEvidence />
    </div>
  );
}

function Result({ run }: { run: LabRun }) {
  const { checks, attempts, duration_ms } = run.result;
  return (
    <div className="space-y-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <Badge tone={run.passed ? "good" : "bad"}>{run.passed ? "Passed" : "Failed"}</Badge>
        <span className="text-slate-600">
          Measured {formatTime(run.created_at)}, in {(duration_ms / 1000).toFixed(1)} s
        </span>
      </p>
      <ChecksTable checks={checks} />
      {attempts.length > 0 && (
        <details>
          <summary className="cursor-pointer text-blue-800">Show each attempt</summary>
          <ol className="mt-1 space-y-0.5">
            {attempts.map((attempt) => (
              <li key={attempt.number}>
                {attempt.number}. {attempt.outcome.replaceAll("_", " ")}
                {attempt.repeat && " (repeat of the stored result)"}
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

function ChecksTable({ checks }: { checks: LabRun["result"]["checks"] }) {
  const cell = "border-t border-slate-200 py-1.5 pr-2 align-top break-words";
  return (
    <table className="w-full text-left text-sm">
      <thead className="text-slate-600">
        <tr>
          <th className="py-1 pr-2 font-medium">Check</th>
          <th className="py-1 pr-2 font-medium">Expected</th>
          <th className="py-1 pr-2 font-medium">Measured</th>
          <th className="py-1 font-medium"><span className="sr-only">Result</span></th>
        </tr>
      </thead>
      <tbody>
        {checks.map((check) => (
          <tr key={check.label}>
            <th scope="row" className={`${cell} font-normal`}>{check.label}</th>
            <td className={cell}>{readable(check.expected)}</td>
            <td className={`${cell} font-medium`}>{readable(check.measured)}</td>
            <td className={`${cell} ${check.passed ? "text-emerald-800" : "text-red-800"}`}>
              {check.passed ? "Pass" : "Fail"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const readable = (value: string) => value.replace(/[[\]']/g, "").replaceAll("_", " ");

function RestartEvidence() {
  return (
    <section aria-label="Restart check"
      className="rounded-xl border border-dashed border-slate-400 bg-slate-50 p-5 text-sm">
      <Section title="Earlier result: restarting the servers">
        <p>
          <Badge>Recorded earlier, not live</Badge> Run on the developer's machine on{" "}
          {formatTime(restartCheck.recorded_at)}. This page cannot restart servers, so it shows the
          output of <code className="font-mono">scripts/verify_restart.py</code>.
        </p>
        <ul className="space-y-0.5">
          {restartCheck.checks.map((check) => (
            <li key={check.label}>
              <span className={check.passed ? "text-emerald-800" : "text-red-800"}>
                {check.passed ? "Pass" : "Fail"}
              </span>{" "}
              {check.label}: {check.measured}
            </li>
          ))}
        </ul>
      </Section>
    </section>
  );
}
