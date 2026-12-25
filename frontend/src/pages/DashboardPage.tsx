import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { messageOf } from "../api";
import { DailyChart, type Day } from "../components/DailyChart";
import { ErrorPanel, Loading, Notice } from "../components/States";
import { bdt, count, dayAt, money, shortTime } from "../format";
import { useGet, useTitle } from "../hooks";
import { serverNow } from "../time";
import type { BookingStatus } from "../types";
import { STATUS_WORDS } from "./BookingsPage";

type Overview = {
  id: number;
  name: string;
  timezone: string;
  first_sale: string | null;
  last_sale: string | null;
  sections: { id: number; name: string }[];
};
type Range = { from: string; to: string };

export function DashboardPage() {
  const { id } = useParams();
  const overview = useGet<Overview>(`/reports/events/${id}/overview`);
  useTitle(overview.data ? `${overview.data.name} dashboard` : "Dashboard");
  if (overview.error) return <ErrorPanel message={messageOf(overview.error)} retry={overview.reload} />;
  if (!overview.data) return <Loading label="Loading the dashboard" />;
  return <Dashboard key={id} event={overview.data} />;
}

function Dashboard({ event }: { event: Overview }) {
  const today = dayAt(new Date(serverNow()).toISOString(), event.timezone);
  const all = {
    from: event.first_sale ? dayAt(event.first_sale, event.timezone) : today,
    to: event.last_sale ? dayAt(event.last_sale, event.timezone) : today,
  };
  const [draft, setDraft] = useState<Range>(all);
  const [range, setRange] = useState<Range>(all);
  const apply = (next: Range) => {
    setDraft(next);
    if (next.from && next.to && next.from <= next.to) setRange(next);
  };
  const invalid = !draft.from || !draft.to || draft.from > draft.to;

  return (
    <div className="page dashboard">
      <div className="dash-head">
        <div>
          <h1>{event.name}</h1>
          <p>Business days in {event.timezone}</p>
        </div>
        <div className="range">
          <label>
            From
            <input type="date" value={draft.from} onChange={(e) => apply({ ...draft, from: e.target.value })} />
          </label>
          <label>
            To
            <input type="date" value={draft.to} onChange={(e) => apply({ ...draft, to: e.target.value })} />
          </label>
          <button className="button" onClick={() => apply(all)}>
            All sales
          </button>
        </div>
      </div>
      {invalid && <Notice tone="warn">The first day must not be after the last day.</Notice>}
      <Sales id={event.id} range={range} />
      <Issues id={event.id} timezone={event.timezone} />
      <Bookings event={event} range={range} />
    </div>
  );
}

type Daily = { days: Day[]; revenue: number; bookings: number };
type Sections = {
  sections: { id: number; name: string; sold: number; capacity: number; occupancy: string }[];
  refunds_paid: number;
  refunds_due: number;
};

function Sales({ id, range }: { id: number; range: Range }) {
  const query = `from=${range.from}&to=${range.to}`;
  const daily = useGet<Daily>(`/reports/events/${id}/daily?${query}`);
  const sections = useGet<Sections>(`/reports/events/${id}/sections?${query}`);
  const failed = daily.error ?? sections.error;
  if (failed) {
    return (
      <ErrorPanel
        message={messageOf(failed)}
        retry={() => {
          daily.reload();
          sections.reload();
        }}
      />
    );
  }
  // While another range loads, the old numbers stay, dimmed.
  const sales = daily.data ?? daily.previous;
  const seats = sections.data ?? sections.previous;
  if (!sales || !seats) return <Loading label="Adding up the sales" />;
  const sold = seats.sections.reduce((sum, section) => sum + section.sold, 0);

  return (
    <div className={daily.loading || sections.loading ? "dim" : ""} aria-busy={daily.loading || sections.loading}>
      <dl className="tiles">
        <div className="lead-tile">
          <dt>Revenue</dt>
          <dd>{bdt(sales.revenue)}</dd>
        </div>
        <div>
          <dt>Bookings</dt>
          <dd>{count(sales.bookings)}</dd>
        </div>
        <div>
          <dt>Seats sold</dt>
          <dd>{count(sold)}</dd>
        </div>
        <div>
          <dt>Refunds paid</dt>
          <dd>{bdt(seats.refunds_paid)}</dd>
        </div>
        <div>
          <dt>Refunds due</dt>
          <dd>{bdt(seats.refunds_due)}</dd>
        </div>
      </dl>
      <div className="dash-grid">
        <section className="panel">
          <h2>Revenue per day (BDT)</h2>
          {sales.bookings === 0 && <p className="hint">Nothing was sold in this range.</p>}
          <DailyChart days={sales.days} />
        </section>
        <section className="panel">
          <h2>Occupancy</h2>
          <ul className="occupancy">
            {seats.sections.map((section) => (
              <li key={section.id}>
                <div>
                  <strong>{section.name}</strong>
                  <span>{section.occupancy}%</span>
                </div>
                <div className="meter" aria-hidden="true">
                  <i style={{ width: `${section.occupancy}%` }} />
                </div>
                <small>
                  {count(section.sold)} of {count(section.capacity)} seats
                </small>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}

type Issue = {
  payment_ref: string;
  booking: string;
  email: string;
  status: string;
  problem: string;
  created_at: string;
};

function Issues({ id, timezone }: { id: number; timezone: string }) {
  const issues = useGet<Issue[]>(`/reports/events/${id}/issues`);
  if (issues.error) return <ErrorPanel message={messageOf(issues.error)} retry={issues.reload} />;
  if (!issues.data) return null;
  return (
    <section className="panel">
      <h2>Payments that need attention</h2>
      {issues.data.length === 0 ? (
        <p className="hint">None. Every payment matches its booking.</p>
      ) : (
        <ul className="issues">
          {issues.data.map((issue) => (
            <li key={issue.payment_ref}>
              <strong>{issue.status === "refund_due" ? "Refund due" : "Wrong amount"}</strong>
              <span>
                {issue.booking}, {issue.email}, {shortTime(issue.created_at, timezone)}
              </span>
              <p>{issue.problem}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

type ListRow = {
  reference: string;
  email: string;
  status: BookingStatus;
  held_at: string;
  payable: number;
  refunded: number;
  seats: { id: string; cancelled: boolean }[];
};
type BookingPageData = { total: number; total_is_exact: boolean; next: string | null; bookings: ListRow[] };

function Bookings({ event, range }: { event: Overview; range: Range }) {
  const [typed, setTyped] = useState("");
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState("");
  const [section, setSection] = useState("");
  // The cursors of the pages before this one, so that "Previous" works.
  const [trail, setTrail] = useState<string[]>([]);

  useEffect(() => {
    const timer = window.setTimeout(() => setEmail(typed.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [typed]);
  useEffect(() => setTrail([]), [email, status, section, range]);

  const query = new URLSearchParams({ ...range, email, status, section, cursor: trail.at(-1) ?? "" });
  const list = useGet<BookingPageData>(`/reports/events/${event.id}/bookings?${query}`);
  const page = list.data ?? list.previous;

  return (
    <section className="panel">
      <h2>Bookings</h2>
      <div className="filters">
        <label>
          Email contains
          <input type="search" value={typed} maxLength={254} onChange={(e) => setTyped(e.target.value)} />
        </label>
        <label>
          Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {Object.entries(STATUS_WORDS).map(([value, word]) => (
              <option key={value} value={value}>
                {word}
              </option>
            ))}
          </select>
        </label>
        <label>
          Section
          <select value={section} onChange={(e) => setSection(e.target.value)}>
            <option value="">All</option>
            {event.sections.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {list.error ? (
        <ErrorPanel message={messageOf(list.error)} retry={list.reload} />
      ) : !page ? (
        <Loading label="Loading bookings" />
      ) : page.bookings.length === 0 ? (
        <p className="hint">No booking matches these filters.</p>
      ) : (
        <div className={list.loading ? "dim" : ""} aria-busy={list.loading}>
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Bookings">
            <table>
              <thead>
                <tr>
                  <th>Booking</th>
                  <th>Customer</th>
                  <th>Seats</th>
                  <th>Status</th>
                  <th>Held on</th>
                  <th className="num">Payable</th>
                  <th className="num">Refunded</th>
                </tr>
              </thead>
              <tbody>
                {page.bookings.map((booking) => (
                  <tr key={booking.reference}>
                    <td>{booking.reference}</td>
                    <td>{booking.email}</td>
                    <td>
                      {booking.seats.map((seat) => (seat.cancelled ? `${seat.id} (cancelled)` : seat.id)).join(", ")}
                    </td>
                    <td>
                      <span className={`badge ${booking.status}`}>{STATUS_WORDS[booking.status]}</span>
                    </td>
                    <td>{shortTime(booking.held_at, event.timezone)}</td>
                    <td className="num">{count(booking.payable / 100)}</td>
                    <td className="num">{booking.refunded ? money(booking.refunded) : "0"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pager">
            <span>
              {page.total_is_exact ? count(page.total) : `More than ${count(page.total)}`} bookings, page{" "}
              {trail.length + 1}
            </span>
            <button className="button" disabled={trail.length === 0} onClick={() => setTrail(trail.slice(0, -1))}>
              Previous
            </button>
            <button
              className="button"
              disabled={!page.next || list.loading}
              onClick={() => page.next && setTrail([...trail, page.next])}
            >
              Next
            </button>
          </div>
        </div>
      )}
      <p className="hint">
        <Link to={`/events/${event.id}`}>See the live seat map</Link>
      </p>
    </section>
  );
}
