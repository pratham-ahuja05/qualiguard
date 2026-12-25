import { useEffect, useState } from "react";
import { api, type RunEvent } from "./api";

const POLL_MS = 1500;
const ERRORS_BEFORE_POLLING = 3;

/**
 * Follows a run's saved events. EventSource reconnects by itself and sends
 * Last-Event-ID, so nothing is missed. If streaming keeps failing, for example
 * behind a proxy that blocks it, this switches to polling the same events.
 * Neither path can start or restart a run.
 */
export function useRunEvents(runId: string, live: boolean, onFinished: () => void) {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [connection, setConnection] = useState<"ok" | "reconnecting" | "polling">("ok");

  useEffect(() => {
    let stopped = false;
    let last = 0;
    let failures = 0;
    let timer: number | undefined;
    let source: EventSource | undefined;

    function add(incoming: RunEvent[]) {
      const fresh = incoming.filter((event) => event.seq > last);
      if (stopped || fresh.length === 0) return;
      last = fresh[fresh.length - 1]!.seq;
      setEvents((known) => [...known, ...fresh]);
    }

    function finish() {
      source?.close();
      if (!stopped) onFinished();
    }

    async function poll() {
      try {
        const page = await api.runEvents(runId, last);
        add(page.events);
        if (page.finished) return live ? finish() : undefined;
      } catch {
        // Keep trying: the run continues on the server either way.
      }
      if (!stopped) timer = window.setTimeout(poll, POLL_MS);
    }

    setEvents([]);
    if (live) {
      source = new EventSource(`/api/runs/${runId}/stream`);
      source.addEventListener("step", (message) => {
        failures = 0;
        setConnection("ok");
        add([JSON.parse((message as MessageEvent<string>).data)]);
      });
      source.addEventListener("end", finish);
      source.onerror = () => {
        failures += 1;
        const givenUp = source?.readyState === EventSource.CLOSED;
        if (givenUp || failures >= ERRORS_BEFORE_POLLING) {
          source?.close();
          setConnection("polling");
          void poll();
        } else {
          setConnection("reconnecting");
        }
      };
    } else {
      void poll();
    }
    return () => {
      stopped = true;
      source?.close();
      window.clearTimeout(timer);
    };
    // onFinished is deliberately omitted: a new callback must not reopen the stream.
  }, [runId, live]);

  return { events, connection };
}
