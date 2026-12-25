/**
 * Server time. The device clock is never used: we keep the server time of the best answer so far
 * and add the time that passed since then on the monotonic clock.
 */
let base: { server: number; local: number; roundTrip: number } | null = null;

export function noteServerTime(server: number, sentAt: number, receivedAt: number): void {
  const roundTrip = receivedAt - sentAt;
  const tooOld = base !== null && receivedAt - base.local > 60_000;
  if (base === null || tooOld || roundTrip <= base.roundTrip) {
    base = { server: server + roundTrip / 2, local: receivedAt, roundTrip };
  }
}

export function serverNow(): number {
  return base === null ? 0 : base.server + (performance.now() - base.local);
}
