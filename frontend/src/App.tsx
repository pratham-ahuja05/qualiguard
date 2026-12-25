import { type FormEvent, useEffect, useState } from "react";
import { api, ApiError, type Session } from "./api";
import { Records } from "./Records";
import { Workspace } from "./Workspace";
import { errorMessage, formatDate, Notice } from "./ui";

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [startupError, setStartupError] = useState("");

  useEffect(() => {
    api.session()
      .then(setSession)
      .catch((error) => {
        if (!(error instanceof ApiError && error.status === 401)) {
          setStartupError(errorMessage(error));
        }
      })
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <p className="p-8 text-slate-600">Loading…</p>;
  if (!session) return <Login startupError={startupError} onLogin={setSession} />;
  return <Shell session={session} onLogout={() => setSession(null)} />;
}

function Login({ startupError, onLogin }: {
  startupError: string;
  onLogin: (session: Session) => void;
}) {
  const [error, setError] = useState(startupError);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      onLogin(await api.login(String(form.get("username")), String(form.get("password"))));
    } catch (failure) {
      setError(errorMessage(failure));
      setBusy(false);
    }
  }

  const input = "mt-1 w-full rounded border border-slate-300 bg-white px-3 py-2";
  return (
    <main className="mx-auto mt-24 max-w-sm rounded-lg border border-slate-200 bg-white p-6">
      <h1 className="text-xl font-semibold">QualiGuard</h1>
      <p className="mt-1 text-sm text-slate-600">Sign in to investigate quality records and review changes.</p>
      <form onSubmit={submit} className="mt-6 space-y-4">
        <label className="block text-sm font-medium">
          Username
          <input name="username" required autoComplete="username" className={input} />
        </label>
        <label className="block text-sm font-medium">
          Password
          <input name="password" type="password" required autoComplete="current-password"
            className={input} />
        </label>
        {error && <Notice tone="bad">{error}</Notice>}
        <button disabled={busy}
          className="w-full rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800">
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </main>
  );
}

function Shell({ session, onLogout }: { session: Session; onLogout: () => void }) {
  const [view, setView] = useState<"workspace" | "records">("workspace");
  const [error, setError] = useState("");

  async function logout() {
    try {
      await api.logout();
      onLogout();
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }

  return (
    <>
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <h1 className="font-semibold">QualiGuard</h1>
          <nav aria-label="Main" className="flex gap-1">
            {(["workspace", "records"] as const).map((name) => (
              <button key={name} onClick={() => setView(name)}
                aria-current={view === name ? "page" : undefined}
                className={`rounded px-3 py-1.5 text-sm ${
                  view === name ? "bg-blue-100 font-medium text-blue-900" : "hover:bg-slate-100"}`}>
                {name === "workspace" ? "Workspace" : "Records"}
              </button>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-4 text-sm text-slate-600">
            <span>Business date: {formatDate(session.business_date)}</span>
            <span>{session.display_name}</span>
            <button onClick={logout} className="font-medium text-blue-800 hover:underline">
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl p-4">
        {error && <Notice tone="bad">{error}</Notice>}
        {/* Kept mounted, so a running investigation and a half-typed question survive. */}
        <div hidden={view !== "workspace"}>
          <Workspace fixturesEnabled={session.fixtures_enabled} />
        </div>
        {view === "records" && <Records />}
      </main>
    </>
  );
}
