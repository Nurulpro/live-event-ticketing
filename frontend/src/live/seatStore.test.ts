import { describe, expect, it } from "vitest";
import { emptyState, load, receive, statusAt, type SeatsMessage, type SeatStatus } from "./seatStore";

const change = (version: number, id: string, status: SeatStatus, until: number | null = null): SeatsMessage => ({
  type: "seats",
  version,
  seats: [{ id, status, until }],
});
const start = load(emptyState, { version: 5, seats: [{ id: "C-1", status: "sold", until: null }] });

describe("seat store", () => {
  it("applies the next version and ignores repeats", () => {
    const next = receive(start, change(6, "C-2", "held", 1000));
    expect(statusAt(next, "C-2", 0)).toBe("held");
    expect(receive(next, change(6, "C-2", "free"))).toBe(next);
  });

  it("notices a gap and is right again after the snapshot", () => {
    const behind = receive(start, change(27, "D-1", "sold"));
    expect(behind.stale).toBe(true);
    expect(statusAt(behind, "D-1", 0)).toBe("free");
    // The snapshot was taken at version 26, just before the message that is waiting.
    const caughtUp = load(behind, { version: 26, seats: [] });
    expect(caughtUp).toMatchObject({ version: 27, stale: false });
    expect(statusAt(caughtUp, "D-1", 0)).toBe("sold");
    expect(statusAt(caughtUp, "C-1", 0)).toBe("free");
  });

  it("notices missed messages from the version alone", () => {
    expect(receive(start, { type: "version", version: 25 }).stale).toBe(true);
    expect(receive(start, { type: "version", version: 5 })).toBe(start);
  });

  it("puts messages that arrive out of order back in order", () => {
    const state = receive(receive(start, change(7, "C-2", "free")), change(6, "C-2", "held", 1000));
    expect(state.version).toBe(7);
    expect(statusAt(state, "C-2", 0)).toBe("free");
  });

  it("never goes back to an older snapshot", () => {
    expect(load(start, { version: 4, seats: [] })).toBe(start);
  });

  it("frees a hold when its time is over", () => {
    const held = receive(start, change(6, "C-2", "held", 1000));
    expect(statusAt(held, "C-2", 999)).toBe("held");
    expect(statusAt(held, "C-2", 1000)).toBe("free");
  });
});
