import { useEffect, useState } from "react";
import { api, type Activity, type QualityRecord, type RecordDetail, type RecordPage } from "./api";
import { Badge, errorMessage, formatDate, formatTime, humanise, Notice, PageTitle, Section } from "./ui";

const NO_FILTERS = { record_type: "", status: "", priority: "", owner: "", search: "" };
const OPTIONS = {
  record_type: ["corrective_action", "nonconformance", "supplier_issue", "audit_finding"],
  status: ["open", "in_progress", "pending_verification", "closed", "cancelled"],
  priority: ["critical", "high", "medium", "low"],
};

export function Records() {
  const [overdue, setOverdue] = useState(false);
  const [filters, setFilters] = useState(NO_FILTERS);
  const [page, setPage] = useState<RecordPage | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<RecordDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true; // ignore a slow response for filters no longer selected
    const query = new URLSearchParams({ limit: "100", overdue: String(overdue) });
    for (const [name, value] of Object.entries(filters)) {
      if (value.trim()) query.set(name, value.trim());
    }
    setError("");
    const timer = window.setTimeout(() => { // one request after typing stops, not one per key
      api.records(query)
        .then((result) => current && setPage(result))
        .catch((failure) => current && setError(errorMessage(failure)));
    }, 200);
    return () => { current = false; window.clearTimeout(timer); };
  }, [overdue, filters]);

  useEffect(() => {
    if (!selected) return;
    let current = true;
    setDetail(null);
    api.record(selected)
      .then((result) => current && setDetail(result))
      .catch((failure) => current && setError(errorMessage(failure)));
    return () => { current = false; };
  }, [selected]);

  const control = "field mt-1 block w-full py-1.5 font-normal text-slate-900";
  const label = "text-xs font-medium text-slate-600";
  return (
    <div className="space-y-5">
      <PageTitle title="Records">Search the quality records and read their history.</PageTitle>
      <div className="grid grid-cols-2 items-end gap-3 border-y border-ink py-4 text-sm sm:grid-cols-3 lg:grid-cols-7">
        <label className={`${label} col-span-2`}>
          Search{" "}
          <input type="search" value={filters.search} maxLength={100}
            placeholder="Title or number"
            onChange={(event) => setFilters({ ...filters, search: event.target.value })}
            className={control} />
        </label>
        {(["record_type", "status", "priority", "owner"] as const).map((name) => (
          <label key={name} className={label}>
            {name === "record_type" ? "Type" : humanise(name)}{" "}
            <select value={filters[name]} className={control}
              onChange={(event) => setFilters({ ...filters, [name]: event.target.value })}>
              <option value="">Any</option>
              {(name === "owner" ? page?.owners ?? [] : OPTIONS[name]).map((value) => (
                <option key={value} value={value}>
                  {name === "owner" ? value : humanise(value)}
                </option>
              ))}
            </select>
          </label>
        ))}
        <label className="flex items-center gap-2 py-2">
          <input type="checkbox" checked={overdue}
            onChange={(event) => setOverdue(event.target.checked)} />
          Overdue only
        </label>
      </div>
      {page && <p className="text-sm text-slate-600">{page.total} records</p>}
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="grid gap-4 lg:grid-cols-2">
        <ul className="max-h-[40rem] divide-y divide-slate-200 self-start overflow-y-auto card">
          {page?.items.map((record) => (
            <li key={record.id}>
              <button onClick={() => setSelected(record.id)}
                aria-current={selected === record.id || undefined}
                className={"row px-4 py-3"}>
                <RecordSummary record={record} />
              </button>
            </li>
          ))}
          {page?.items.length === 0 && (
            <li className="p-4 text-sm text-slate-600">No records match these filters.</li>
          )}
          {!page && !error && <li className="p-4 text-sm text-slate-600">Loading records…</li>}
        </ul>
        <div className="card self-start p-5">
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
      <div className="flex flex-wrap items-baseline gap-x-3 text-sm">
        <span className="record-no">{record.record_number}</span>
        <Badge>{humanise(record.status)}</Badge>
        {record.priority === "critical" && <Badge tone="bad">Critical</Badge>}
        {record.is_overdue && <Badge tone="warn">Overdue</Badge>}
      </div>
      <p className="text-base font-semibold">{record.title}</p>
      <p className="text-sm text-slate-600">
        {record.owner}, due {formatDate(record.due_date)}, version {record.version}
      </p>
    </div>
  );
}

export function ActivityList({ items }: { items: Activity[] }) {
  return (
    <ol className="divide-y divide-slate-200 border-y border-slate-200">
      {items.map((item) => (
        <li key={item.id} className="py-2.5 text-sm">
          <p className="text-slate-600">
            {humanise(item.kind)}, {item.author}, {formatTime(item.occurred_at)}
          </p>
          <p>{item.body}</p>
        </li>
      ))}
    </ol>
  );
}
