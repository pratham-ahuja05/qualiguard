// Typed client for the backend. All calls are same-origin; cookies are HttpOnly.

export interface Session {
  username: string;
  display_name: string;
  csrf_token: string;
  business_date: string;
  fixtures_enabled: boolean;
}

export interface QualityRecord {
  id: string;
  record_number: string;
  record_type: string;
  title: string;
  status: string;
  priority: string;
  owner: string;
  due_date: string;
  version: number;
  is_overdue: boolean;
}

export interface RecordPage {
  items: QualityRecord[];
  total: number;
  owners: string[];
}

export interface Activity {
  id: string;
  occurred_at: string;
  author: string;
  kind: string;
  body: string;
  old_value: string | null;
  new_value: string | null;
}

export interface RecordDetail {
  record: QualityRecord;
  description: string;
  activities: Activity[];
}

export type ProposalStatus = "pending" | "applied" | "rejected" | "stale";
export type FieldName = "due_date" | "owner" | "status";

export interface Proposal {
  id: string;
  record_id: string;
  origin: "fixture" | "agent";
  run_id: string | null;
  base_version: number;
  before_snapshot: {
    record_number: string;
    title: string;
    priority: string;
    status: string;
    owner: string;
    due_date: string;
  };
  changes: Partial<Record<FieldName, { before: string; after: string }>>;
  reason: string;
  warnings: string[];
  requires_justification: boolean;
  status: ProposalStatus;
  created_at: string;
  decided_at: string | null;
  decision_justification: string | null;
  resulting_version: number | null;
  conflicting_version: number | null;
}

export interface AuditEvent {
  id: number;
  occurred_at: string;
  event_type: string;
  db_role: string;
  correlation_id: string;
  data: Record<string, unknown>;
}

export interface AuditEntry extends AuditEvent {
  actor_type: "user" | "agent";
  record_number: string | null;
}

export interface ProposalDetail {
  proposal: Proposal;
  current: QualityRecord;
  evidence: Activity[];
  audit: AuditEvent[];
}

export type RunStatus =
  | "running" | "completed" | "needs_clarification" | "failed" | "interrupted";

/** A history entry the server confirmed belongs to the cited record. */
export interface Evidence {
  activity_id: string;
  record_number: string;
  occurred_at: string;
  author: string;
  kind: string;
  text: string;
}

export interface Finding {
  record_number: string;
  title: string;
  due_date: string;
  reason_status: "documented" | "missing" | "contradictory" | "not_applicable";
  explanation: string;
  flags: string[];
  evidence: Evidence[];
}

export interface Run {
  id: string;
  request_text: string;
  continues_run_id: string | null;
  status: RunStatus;
  model_label: string;
  answer: { summary: string; outcome: string; findings: Finding[]; notices: string[] } | null;
  outcome_code: string | null;
  outcome_message: string | null;
  created_at: string;
}

export interface RunEvent {
  seq: number;
  event_type: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface RunAudit {
  run: Run;
  events: RunEvent[];
  proposals: Proposal[];
  audit: AuditEntry[];
  changes: {
    record_number: string;
    kind: string;
    author: string;
    occurred_at: string;
    old_value: string | null;
    new_value: string | null;
  }[];
}

export type LabExperiment = "ten_approvals" | "stale_edit" | "delayed_reply" | "malicious_note";

export interface LabRun {
  id: string;
  experiment: LabExperiment;
  passed: boolean;
  result: {
    checks: { label: string; expected: string; measured: string; passed: boolean }[];
    attempts: { number: number; outcome: string; repeat: boolean }[];
    duration_ms: number;
  };
  created_at: string;
}

export interface Usage {
  model_label: string;
  model_is_live: boolean;
  runs_used: number;
  runs_limit: number;
  demo_available: boolean;
}

export interface FixtureScenario {
  key: string;
  label: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }

  /** Worth waiting for: unreachable, or a host's gateway or "starting up" page. */
  get isStarting(): boolean {
    return this.code === "network" || this.code === "starting"
      || this.code === "database_unavailable";
  }
}

let csrfToken = "";

async function request<T>(path: string, body?: unknown, method = "GET"): Promise<T> {
  const headers: Record<string, string> = {};
  if (method !== "GET") headers["X-CSRF-Token"] = csrfToken;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(`/api${path}`, { method, headers, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "network", "The server cannot be reached. Check that it is running.");
  }
  // Our API always answers in JSON. Anything else comes from the host in front of it.
  const isJson = response.headers.get("Content-Type")?.includes("application/json");
  if (response.status !== 204 && !isJson) {
    throw new ApiError(503, "starting", "The server is starting. Try again in a minute.");
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      payload?.error?.code ?? "unknown",
      payload?.error?.message ?? "The server returned an unexpected error.",
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

function remember(session: Session): Session {
  csrfToken = session.csrf_token;
  return session;
}

export const api = {
  session: () => request<Session>("/auth/session").then(remember),
  login: (username: string, password: string) =>
    request<Session>("/auth/login", { username, password }, "POST").then(remember),
  logout: () => request<void>("/auth/logout", undefined, "POST"),
  records: (filters: URLSearchParams) =>
    request<RecordPage>(`/records?${filters}`),
  record: (id: string) => request<RecordDetail>(`/records/${id}`),
  proposals: () => request<Proposal[]>("/proposals"),
  proposal: (id: string) => request<ProposalDetail>(`/proposals/${id}`),
  decide: (id: string, decision: "approve" | "reject", justification: string) =>
    request<{ outcome: string; replayed: boolean }>(
      `/proposals/${id}/decision`,
      { decision, justification: justification || null },
      "POST",
    ),
  startRun: (message: string, requestKey: string, continuesRunId: string | null) =>
    request<Run>(
      "/runs",
      { message, request_key: requestKey, continues_run_id: continuesRunId },
      "POST",
    ),
  runs: () => request<Run[]>("/runs"),
  run: (id: string) => request<{ run: Run; proposals: Proposal[] }>(`/runs/${id}`),
  runEvents: (id: string, after: number) =>
    request<{ events: RunEvent[]; finished: boolean }>(`/runs/${id}/events?after=${after}`),
  audit: (before?: number) =>
    request<AuditEntry[]>(`/audit?limit=50${before ? `&before=${before}` : ""}`),
  runAudit: (id: string) => request<RunAudit>(`/audit/runs/${id}`),
  lab: () => request<{ runs: LabRun[]; used: number; limit: number }>("/lab"),
  runLab: (key: LabExperiment) => request<LabRun>(`/lab/${key}`, undefined, "POST"),
  usage: () => request<Usage>("/usage"),
  fixtures: () => request<FixtureScenario[]>("/dev/fixtures"),
  createFixture: (key: string) =>
    request<{ proposal_ids: string[] }>(`/dev/fixtures/${key}`, undefined, "POST"),
};
