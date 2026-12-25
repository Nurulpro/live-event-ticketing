import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ApiError, get, messageOf, NetworkError, post } from "../api";
import { useAuth } from "../auth";
import { couponMessage, PriceBreakdown } from "../components/PriceBreakdown";
import { SEAT_WORDS, SeatFace, SeatGrid, type SeatView } from "../components/SeatGrid";
import { ErrorPanel, Loading, Notice } from "../components/States";
import { bdt, clock, eventTime, listOf } from "../format";
import { useGet, useServerNow, useTitle } from "../hooks";
import { statusAt } from "../live/seatStore";
import { useLiveSeats } from "../live/useLiveSeats";
import type { Booking, EventLayout, Quote, Violation } from "../types";

export function SeatMapPage() {
  const id = Number(useParams().id);
  const layout = useGet<EventLayout>(`/events/${id}`);
  useTitle(layout.data?.name ?? "Seats");

  if (layout.error) return <ErrorPanel message={messageOf(layout.error)} retry={layout.reload} />;
  if (!layout.data) return <Loading label="Setting up the hall" />;
  return <SeatMap key={id} event={layout.data} />;
}

const LEGEND: SeatView[] = ["free", "selected", "held", "sold", "yours"];

function SeatMap({ event }: { event: EventLayout }) {
  const { user } = useAuth();
  const buyer = user?.role === "customer";
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { state, connection, error, refresh } = useLiveSeats(event.id);
  const now = useServerNow();
  const bookings = useGet<Booking[]>(buyer ? "/bookings" : null);

  const sectionOf = useMemo(() => {
    const map = new Map<string, EventLayout["sections"][number]>();
    for (const section of event.sections)
      for (const row of section.rows)
        for (let n = 1; n <= row.seats; n += 1) map.set(`${row.label}-${n}`, section);
    return map;
  }, [event]);
  const order = useMemo(() => new Map([...sectionOf.keys()].map((id, index) => [id, index])), [sectionOf]);

  const [selected, setSelected] = useState<string[]>(() =>
    (params.get("seats") ?? "").split(",").filter((id) => sectionOf.has(id)).slice(0, event.max_seats),
  );
  const [active, setActive] = useState(
    () => (selected[0] && sectionOf.get(selected[0])?.id) || event.sections[0]?.id,
  );
  const [coupon, setCoupon] = useState("");
  const [party, setParty] = useState(Math.min(2, event.max_seats));
  const [quote, setQuote] = useState<Quote | null>(null);
  const [violations, setViolations] = useState<Violation[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const key = useRef<string | null>(null);

  const ownHolds = useMemo(
    () =>
      (bookings.data ?? []).filter(
        (b) => b.event.id === event.id && b.status === "held" && b.hold_expires_at > now,
      ),
    [bookings.data, event.id, now],
  );
  const own = useMemo(() => new Set(ownHolds.flatMap((b) => b.seats.map((s) => s.id))), [ownHolds]);

  // Remember the selection in the address, so that a refresh keeps it.
  useEffect(() => {
    setParams(selected.length ? { seats: selected.join(",") } : {}, { replace: true });
  }, [selected, setParams]);

  const dropTaken = useCallback((taken: string[]) => {
    setSelected((current) => {
      const lost = current.filter((id) => taken.includes(id));
      if (lost.length === 0) return current;
      const rest = current.filter((id) => !taken.includes(id));
      setNotice(
        `${listOf(lost)} ${lost.length === 1 ? "was" : "were"} just taken by someone else.` +
          (rest.length ? ` ${listOf(rest)} ${rest.length === 1 ? "is" : "are"} still selected.` : ""),
      );
      return rest;
    });
  }, []);

  // The live map took a selected seat away. During our own request it may be ourselves.
  useEffect(() => {
    if (busy || state.version < 0) return;
    const taken = selected.filter((id) => statusAt(state, id, now) !== "free");
    if (taken.length) dropTaken(taken);
  }, [busy, dropTaken, now, selected, state]);

  // Ask the server for the price and the rules. The browser never calculates either.
  useEffect(() => {
    if (selected.length === 0) {
      setQuote(null);
      setViolations([]);
      return;
    }
    let current = true;
    const timer = window.setTimeout(() => {
      post<Quote>(`/events/${event.id}/quote`, { seats: selected, coupon }).then(
        (data) => {
          if (!current) return;
          setQuote(data);
          setViolations(data.violations);
        },
        () => {}, // only a preview: the hold itself reports every problem
      );
    }, 200);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [coupon, event.id, selected, state.version]);

  const change = useCallback((next: (current: string[]) => string[]) => {
    key.current = null; // another selection is another request
    setNotice(null);
    setSelected(next);
  }, []);

  const toggle = useCallback(
    (id: string) => {
      if (!buyer) return;
      if (!selected.includes(id) && selected.length >= event.max_seats) {
        setNotice(`A booking has at most ${event.max_seats} seats. Take one out first.`);
        return;
      }
      change((current) =>
        current.includes(id)
          ? current.filter((other) => other !== id)
          : [...current, id].sort((a, b) => (order.get(a) ?? 0) - (order.get(b) ?? 0)),
      );
    },
    [buyer, change, event.max_seats, order, selected],
  );

  const viewOf = (id: string): SeatView => {
    if (own.has(id)) return "yours";
    const status = statusAt(state, id, now);
    if (status !== "free") return status;
    return selected.includes(id) ? "selected" : "free";
  };

  const findSeats = async () => {
    try {
      const { seats } = await get<{ seats: string[] | null }>(
        `/events/${event.id}/suggest?seats=${party}&section=${active}`,
      );
      if (!seats) {
        const name = event.sections.find((s) => s.id === active)?.name;
        change((current) => current);
        setNotice(`${name} has no ${party} seats together any more. Try another section or fewer seats.`);
        return;
      }
      change(() => seats);
      requestAnimationFrame(() =>
        document
          .querySelector(`[data-seat="${seats[Math.floor(seats.length / 2)]}"]`)
          ?.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" }),
      );
    } catch (reason) {
      setNotice(messageOf(reason));
    }
  };

  const hold = async () => {
    setBusy(true);
    setNotice(null);
    // The same key until the server has answered: a retry after a lost answer gets the same hold.
    key.current ??= crypto.randomUUID();
    try {
      const booking = await post<Booking>(
        "/holds",
        { event_id: event.id, seats: selected, coupon },
        { headers: { "Idempotency-Key": key.current } },
      );
      void navigate(`/checkout/${booking.reference}`);
    } catch (reason) {
      if (!(reason instanceof NetworkError)) key.current = null;
      if (reason instanceof ApiError && reason.taken.length) {
        dropTaken(reason.taken);
        void refresh();
      } else if (reason instanceof ApiError && reason.violations.length) {
        setViolations(reason.violations);
        setOpen(true);
      } else {
        setNotice(messageOf(reason));
      }
      setBusy(false);
    }
  };

  if (state.version < 0) {
    return error ? (
      <ErrorPanel message={error} retry={() => void refresh()} />
    ) : (
      <Loading label={connection === "reconnecting" ? "Waiting for your connection" : "Loading the seats"} />
    );
  }

  const freeIn = (section: EventLayout["sections"][number]) =>
    section.rows.reduce(
      (sum, row) =>
        sum +
        Array.from({ length: row.seats }).filter((_, i) => statusAt(state, `${row.label}-${i + 1}`, now) === "free")
          .length,
      0,
    );
  const free = event.sections.map(freeIn);
  const soldOut = free.every((n) => n === 0);
  const couponNote = quote && couponMessage(quote.price, coupon.trim().toUpperCase());

  return (
    <div className="hall">
      <section className="hall-main" aria-labelledby="event-name">
        <div className="event-head">
          <h1 id="event-name">{event.name}</h1>
          <p>
            {eventTime(event.starts_at, event.timezone)}, {event.venue}
          </p>
          <p className={`live ${connection}`} role="status" data-testid="connection">
            {connection === "live" ? "Live" : connection === "connecting" ? "Connecting" : "Reconnecting"}
          </p>
        </div>

        {connection === "reconnecting" && (
          <Notice tone="warn">
            The connection is lost, so seats may be out of date. Your selection is safe. The map corrects itself as
            soon as you are back online.
          </Notice>
        )}
        {ownHolds.map((booking) => (
          <Notice key={booking.reference} tone="good">
            You are holding {listOf(booking.seats.map((s) => s.id))} for {clock(booking.hold_expires_at - now)}.{" "}
            <Link to={`/checkout/${booking.reference}`}>Go to checkout</Link>
          </Notice>
        ))}
        {soldOut && <Notice>Every seat is taken right now. A hold that runs out shows up here at once.</Notice>}

        <div className="sections" role="group" aria-label="Sections">
          {event.sections.map((section, index) => (
            <button
              key={section.id}
              aria-pressed={active === section.id}
              onClick={() => {
                setActive(section.id);
                document.getElementById(`section-${section.id}`)?.scrollIntoView({ block: "nearest" });
              }}
            >
              <strong>{section.name}</strong>
              <span>{bdt(section.price)}</span>
              <span>{free[index] ? `${free[index]} free` : "Full"}</span>
            </button>
          ))}
        </div>

        {buyer && !soldOut && (
          <div className="finder">
            <div className="stepper" role="group" aria-label="Number of seats">
              <button onClick={() => setParty(party - 1)} disabled={party <= 1} aria-label="One seat fewer">
                −
              </button>
              <output aria-live="polite">
                {party} {party === 1 ? "seat" : "seats"}
              </output>
              <button
                onClick={() => setParty(party + 1)}
                disabled={party >= event.max_seats}
                aria-label="One seat more"
              >
                +
              </button>
            </div>
            <button className="button" onClick={() => void findSeats()}>
              Find the best {party === 1 ? "seat" : `${party} together`}
            </button>
          </div>
        )}

        <div className="stage" aria-hidden="true">
          Stage
        </div>
        {event.sections.map((section) => (
          <div
            key={section.id}
            id={`section-${section.id}`}
            className={`section ${active === section.id ? "active" : ""}`}
          >
            <h2>
              {section.name} <span>{bdt(section.price)}</span>
            </h2>
            <SeatGrid section={section} viewOf={viewOf} onToggle={toggle} />
          </div>
        ))}

        <ul className="legend" aria-label="What the seats look like">
          {LEGEND.map((view) => (
            <li key={view}>
              <span className={`seat ${view}`} aria-hidden="true">
                <SeatFace view={view} number={7} />
              </span>
              {SEAT_WORDS[view]}
            </li>
          ))}
        </ul>
      </section>

      <aside className={`tray ${open ? "open" : ""}`} aria-label="Your selection">
        {notice && (
          <Notice tone="warn" onClose={() => setNotice(null)}>
            {notice}
          </Notice>
        )}
        {!buyer ? (
          <p>
            You see the map as its organizer. <Link to={`/organizer/events/${event.id}`}>Open the dashboard</Link>
          </p>
        ) : selected.length === 0 ? (
          <p className="tray-empty">Tap a seat to select it, up to {event.max_seats} for one booking.</p>
        ) : (
          <>
            {violations.length > 0 && (
              <Notice tone="warn">
                {violations.map((violation) => (
                  <p key={violation.rule}>
                    {violation.message}
                    {violation.rule === "LONELY_SEAT" && " Move your selection by one, or add the seat."}
                  </p>
                ))}
              </Notice>
            )}
            <div className="tray-head">
              <h2>
                {selected.length} {selected.length === 1 ? "seat" : "seats"}
                <span>{quote ? bdt(quote.price.payable) : "…"}</span>
              </h2>
              <button className="more" aria-expanded={open} aria-controls="tray-details" onClick={() => setOpen(!open)}>
                {open ? "Less" : "Details"}
              </button>
            </div>
            <ul className="chosen">
              {selected.map((id) => (
                <li key={id}>
                  <button onClick={() => toggle(id)} aria-label={`Remove seat ${id}`}>
                    {id} <span aria-hidden="true">×</span>
                  </button>
                </li>
              ))}
            </ul>
            <div id="tray-details" className="tray-details">
              <label>
                Coupon
                <input
                  value={coupon}
                  maxLength={40}
                  autoCapitalize="characters"
                  autoComplete="off"
                  onChange={(event) => {
                    key.current = null;
                    setCoupon(event.target.value);
                  }}
                />
              </label>
              {couponNote && <p className="hint">{couponNote}</p>}
              {quote && <PriceBreakdown price={quote.price} />}
            </div>
            <button
              className="button primary wide"
              onClick={() => void hold()}
              disabled={busy || violations.length > 0}
            >
              {busy ? "Holding your seats" : `Hold for ${Math.round(event.hold_seconds / 60)} minutes`}
            </button>
          </>
        )}
      </aside>
    </div>
  );
}
