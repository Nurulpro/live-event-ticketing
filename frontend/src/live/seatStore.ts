/**
 * The seat state of one browser, and the rule that decides whether it can be trusted.
 *
 * Every change carries a version that grows by exactly one. version + 1 is applied, an older one is
 * ignored, and anything further ahead means that messages are missing: then a new snapshot is needed.
 */
export type SeatStatus = "free" | "held" | "sold";
export type SeatChange = { id: string; status: SeatStatus; until: number | null };
export type SeatsMessage = { type: "seats"; version: number; seats: SeatChange[] };
export type VersionMessage = { type: "version"; version: number };
export type LiveMessage = SeatsMessage | VersionMessage;
export type Snapshot = { version: number; seats: SeatChange[] };

export type SeatState = {
  version: number;
  /** Only seats that are not free. */
  seats: ReadonlyMap<string, SeatChange>;
  /** Changes that arrived ahead of their turn. */
  waiting: SeatsMessage[];
  stale: boolean;
};

export const emptyState: SeatState = { version: -1, seats: new Map(), waiting: [], stale: true };

export function receive(state: SeatState, message: LiveMessage): SeatState {
  if (message.version <= state.version) return state;
  if (message.type === "version") return { ...state, stale: true };
  return replay({ ...state, waiting: [...state.waiting, message] });
}

export function load(state: SeatState, snapshot: Snapshot): SeatState {
  if (snapshot.version < state.version) return state;
  const seats = new Map(snapshot.seats.map((seat) => [seat.id, seat]));
  return replay({ version: snapshot.version, seats, waiting: state.waiting, stale: false });
}

function replay(state: SeatState): SeatState {
  let { version } = state;
  const seats = new Map(state.seats);
  const waiting: SeatsMessage[] = [];
  for (const message of [...state.waiting].sort((a, b) => a.version - b.version)) {
    if (message.version <= version) continue;
    if (message.version !== version + 1) {
      waiting.push(message);
      continue;
    }
    version = message.version;
    for (const seat of message.seats) {
      if (seat.status === "free") seats.delete(seat.id);
      else seats.set(seat.id, seat);
    }
  }
  return { version, seats, waiting, stale: state.stale || waiting.length > 0 };
}

/** A hold that has run out is free, also when no message says so. */
export function statusAt(state: SeatState, id: string, now: number): SeatStatus {
  const seat = state.seats.get(id);
  if (!seat || (seat.until !== null && seat.until <= now)) return "free";
  return seat.status;
}
