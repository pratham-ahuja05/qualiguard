import { useEffect, useState } from "react";
import { api, type Activity, type QualityRecord, type RecordDetail } from "./api";
import { Badge, errorMessage, formatDate, formatTime, humanise, Notice, Section } from "./ui";

export function Records() {
  const [overdue, setOverdue] = useState(true);
  const [type, setType] = useState("corrective_action");
  const [page, setPage] = useState<{ items: QualityRecord[]; total: number } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<RecordDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true; // ignore a slow response for filters no longer selected
    const filters = new URLSearchParams({ limit: "100", overdue: String(overdue) });
    if (type) filters.set("record_type", type);
    setError("");
    api.records(filters)
      .then((result) => current && setPage(result))
      .catch((failure) => current && setError(errorMessage(failure)));
    return () => { current = false; };
  }, [overdue, type]);

  useEffect(() => {
    if (!selected) return;
    let current = true;
    setDetail(null);
    api.record(selected)
      .then((result) => current && setDetail(result))
      .catch((failure) => current && setError(errorMessage(failure)));
    return () => { current = false; };
  }, [selected]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4 text-sm">
        <label>
          Type{" "}
          <select value={type} onChange={(event) => setType(event.target.value)}
            className="rounded border border-slate-300 bg-white px-2 py-1">
            <option value="">All types</option>
            <option value="corrective_action">Corrective actions</option>
            <option value="nonconformance">Nonconformances</option>
            <option value="supplier_issue">Supplier issues</option>
            <option value="audit_finding">Audit findings</option>
          </select>
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={overdue}
            onChange={(event) => setOverdue(event.target.checked)} />
          Overdue only
        </label>
        {page && <span className="text-slate-600">{page.total} records</span>}
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="grid gap-4 lg:grid-cols-2">
        <ul className="divide-y divide-slate-200 self-start rounded-lg border border-slate-200 bg-white">
          {page?.items.map((record) => (
            <li key={record.id}>
              <button onClick={() => setSelected(record.id)}
                aria-current={selected === record.id || undefined}
                className={`w-full p-3 text-left hover:bg-slate-50 ${
                  selected === record.id ? "bg-blue-50" : ""}`}>
                <RecordSummary record={record} />
              </button>
            </li>
          ))}
          {page?.items.length === 0 && (
            <li className="p-4 text-sm text-slate-600">No records match these filters.</li>
          )}
          {!page && !error && <li className="p-4 text-sm text-slate-600">Loading records…</li>}
        </ul>
        <div className="self-start rounded-lg border border-slate-200 bg-white p-4">
          {detail ? (
            <div className="space-y-4">
              <RecordSummary record={detail.record} />
              <p className="text-sm">{detail.description}</p>
              <Section title="Activity history">
                <ActivityList items={detail.activities} />
              </Section>
            </div>
          ) : (
            <p className="text-sm text-slate-600">
              {selected ? "Loading record…" : "Select a record to see its history."}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

function RecordSummary({ record }: { record: QualityRecord }) {
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-mono text-slate-600">{record.record_number}</span>
        <Badge>{humanise(record.status)}</Badge>
        {record.priority === "critical" && <Badge tone="bad">Critical</Badge>}
        {record.is_overdue && <Badge tone="warn">Overdue</Badge>}
      </div>
      <p className="font-medium">{record.title}</p>
      <p className="text-sm text-slate-600">
        {record.owner}, due {formatDate(record.due_date)}, version {record.version}
      </p>
    </div>
  );
}

export function ActivityList({ items }: { items: Activity[] }) {
  return (
    <ol className="space-y-3">
      {items.map((item) => (
        <li key={item.id} className="border-l-2 border-slate-200 pl-3 text-sm">
          <p className="text-slate-600">
            {humanise(item.kind)}, {item.author}, {formatTime(item.occurred_at)}
          </p>
          <p>{item.body}</p>
        </li>
      ))}
    </ol>
  );
}
