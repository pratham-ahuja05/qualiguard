import { type FormEvent, useEffect, useState } from "react";
import { api, ApiError, type Session } from "./api";
import { Audit } from "./Audit";
import { Lab } from "./Lab";
import { Records } from "./Records";
import { Workspace } from "./Workspace";
import { errorMessage, formatDate, Logo, Notice } from "./ui";

const RETRY_MS = 3000;
const GIVE_UP_MS = 150_000;

/** Free hosting stops idle servers, so the first request may have to wait for one to start. */
async function openSession(onWaiting: () => void): Promise<Session | null> {
  const started = Date.now();
  const timer = window.setTimeout(onWaiting, 2000); // a slow answer is also a sleeping server
  try {
    for (;;) {
      try {
        return await api.session();
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null;
        const wait = error instanceof ApiError && error.isStarting;
        if (!wait || Date.now() - started > GIVE_UP_MS) throw error;
        onWaiting();
        await new Promise((resolve) => window.setTimeout(resolve, RETRY_MS));
      }
    }
  } finally {
    window.clearTimeout(timer);
  }
}

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [waiting, setWaiting] = useState(false);
  const [startupError, setStartupError] = useState("");

  useEffect(() => {
    openSession(() => setWaiting(true))
      .then(setSession)
      .catch((error) => setStartupError(errorMessage(error)))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <main role="status" className="card mx-auto mt-24 max-w-sm space-y-3 p-8 text-slate-600">
        <Logo />
        <p>{waiting ? "Starting the server…" : "Loading…"}</p>
        {waiting && (
          <p className="text-sm">
            It stops when nobody is using the demo. Starting again takes about a minute, and this
            page continues by itself.
          </p>
        )}
      </main>
    );
  }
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

  const input = "field mt-1 w-full font-normal";
  return (
    <main className="grid min-h-screen grid-rows-[auto_1fr] lg:grid-cols-2 lg:grid-rows-1">
      <div className="on-dark flex flex-col justify-between gap-10 bg-ink p-6 text-white sm:p-10 lg:p-16">
        <h1><Logo /></h1>
        <div className="max-w-md">
          <p className="text-2xl leading-snug font-semibold tracking-tight text-balance lg:text-4xl">
            The agent investigates. You decide.
          </p>
          <p className="mt-4 text-slate-300">
            Find out why quality actions are late, see the notes behind each answer, and approve
            every change yourself.
          </p>
        </div>
        <p className="hidden text-sm text-slate-300 lg:block">
          Demo with fictional automotive quality records
        </p>
      </div>
      <div className="flex justify-center p-6 sm:p-10 lg:items-center">
        <div className="w-full max-w-sm">
          <h2 className="text-2xl font-semibold tracking-tight text-ink">Welcome</h2>
          <p className="mt-1 text-sm text-slate-600">Sign in with your demo login.</p>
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
              className="btn-primary w-full py-2.5">
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </form>
        </div>
      </div>
    </main>
  );
}

const VIEWS = {
  workspace: "Workspace", records: "Records", audit: "Audit", lab: "Reliability Lab",
} as const;
type View = keyof typeof VIEWS;

function viewFromUrl(): View {
  const name = window.location.hash.slice(1);
  return name in VIEWS ? (name as View) : "workspace";
}

function Shell({ session, onLogout }: { session: Session; onLogout: () => void }) {
  const [view, setView] = useState<View>(viewFromUrl);
  useEffect(() => {
    const follow = () => setView(viewFromUrl());
    window.addEventListener("hashchange", follow); // the back button works too
    return () => window.removeEventListener("hashchange", follow);
  }, []);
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
      <header className="on-dark bg-ink text-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-8 gap-y-1 px-4 pt-3 sm:px-6 lg:pt-0">
          <h1><Logo /></h1>
          <nav aria-label="Main" className="order-last flex w-full gap-5 overflow-x-auto lg:order-none lg:w-auto">
            {(Object.keys(VIEWS) as View[]).map((name) => (
              <a key={name} href={`#${name}`}
                aria-current={view === name ? "page" : undefined}
                className={`border-b-3 py-3 lg:border-t-3 lg:border-t-transparent text-sm font-medium whitespace-nowrap -outline-offset-2 lg:py-5 ${
                  view === name
                    ? "border-b-signal text-white"
                    : "border-b-transparent text-slate-300 hover:text-white"}`}>
                {VIEWS[name]}
              </a>
            ))}
          </nav>
          <div className="flex w-full items-center justify-between gap-4 text-sm text-slate-300 sm:ml-auto sm:w-auto">
            <span>Business date: {formatDate(session.business_date)}</span>
            <span className="hidden sm:inline">{session.display_name}</span>
            <button onClick={logout} className="font-medium text-white underline-offset-4 hover:underline">
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {error && <Notice tone="bad">{error}</Notice>}
        {/* Kept mounted, so a running investigation and a half-typed question survive. */}
        <div hidden={view !== "workspace"}>
          <Workspace fixturesEnabled={session.fixtures_enabled} />
        </div>
        {view === "records" && <Records />}
        {view === "audit" && <Audit />}
        {view === "lab" && <Lab />}
      </main>
    </>
  );
}
