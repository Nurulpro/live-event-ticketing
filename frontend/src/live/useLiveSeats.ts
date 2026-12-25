import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { ApiError, get, messageOf } from "../api";
import { emptyState, load, receive, type LiveMessage, type SeatState, type Snapshot } from "./seatStore";

export type Connection = "connecting" | "live" | "reconnecting";

const SYNC_EVERY = 8_000;
const ANSWER_WITHIN = 4_000;
const MAX_BACKOFF = 8_000;
const NOT_ALLOWED = 4404;

type Action = { snapshot: Snapshot } | { message: LiveMessage };
const reduce = (state: SeatState, action: Action) =>
  "snapshot" in action ? load(state, action.snapshot) : receive(state, action.message);

export function useLiveSeats(eventId: number) {
  const [state, dispatch] = useReducer(reduce, emptyState);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [error, setError] = useState<string | null>(null);
  const loading = useRef(false);

  const refresh = useCallback(async () => {
    if (loading.current) return;
    loading.current = true;
    try {
      dispatch({ snapshot: await get<Snapshot>(`/events/${eventId}/seats`) });
      setError(null);
    } catch (reason) {
      if (reason instanceof ApiError) setError(messageOf(reason));
    } finally {
      loading.current = false;
    }
  }, [eventId]);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retry: number | undefined;
    let deadline: number | undefined;
    let failures = 0;
    let stopped = false;

    const connect = () => {
      window.clearTimeout(retry);
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      const current = new WebSocket(`${scheme}://${location.host}/ws/events/${eventId}`);
      socket = current;
      deadline = window.setTimeout(() => drop(current), ANSWER_WITHIN);

      current.onmessage = (event: MessageEvent<string>) => {
        if (socket !== current) return;
        window.clearTimeout(deadline);
        failures = 0;
        setConnection("live");
        dispatch({ message: JSON.parse(event.data) as LiveMessage });
      };
      current.onclose = (event) => {
        if (socket !== current) return;
        if (event.code === NOT_ALLOWED) {
          stopped = true;
          void refresh(); // REST gives the readable reason
          return;
        }
        drop(current);
      };
    };

    /** Gives up on a socket without waiting for the browser, which can take minutes to notice. */
    const drop = (current: WebSocket) => {
      if (socket !== current || stopped) return;
      socket = null;
      window.clearTimeout(deadline);
      current.close();
      setConnection("reconnecting");
      // Random part: thousands of browsers must not come back in the same moment.
      const wait = Math.min(MAX_BACKOFF, 500 * 2 ** failures) * (0.5 + Math.random() / 2);
      failures += 1;
      retry = window.setTimeout(connect, wait);
    };

    const sync = window.setInterval(() => {
      const current = socket;
      if (current?.readyState !== WebSocket.OPEN) return;
      current.send('{"type":"sync"}');
      window.clearTimeout(deadline);
      deadline = window.setTimeout(() => drop(current), ANSWER_WITHIN);
    }, SYNC_EVERY);

    const offline = () => socket && drop(socket);
    const online = () => {
      if (!socket && !stopped) {
        failures = 0;
        connect();
      }
    };
    window.addEventListener("offline", offline);
    window.addEventListener("online", online);
    connect();
    return () => {
      stopped = true;
      window.clearInterval(sync);
      window.clearTimeout(retry);
      window.clearTimeout(deadline);
      window.removeEventListener("offline", offline);
      window.removeEventListener("online", online);
      socket?.close();
    };
  }, [eventId, refresh]);

  // Load at the start, and whenever the version shows that something is missing.
  useEffect(() => {
    if (!state.stale) return;
    void refresh();
    const again = window.setInterval(() => void refresh(), 2_000);
    return () => window.clearInterval(again);
  }, [state.stale, refresh]);

  return { state, connection, error, refresh };
}
