import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router";
import { messageOf, post } from "../api";
import { couponMessage, PriceBreakdown } from "../components/PriceBreakdown";
import { ErrorPanel, Loading, Notice } from "../components/States";
import { bdt, clock, eventTime, listOf } from "../format";
import { useGet, useServerNow, useTitle } from "../hooks";
import type { Booking } from "../types";

export function sameSeats(booking: Booking): string {
  return `/events/${booking.event.id}?seats=${booking.seats.map((seat) => seat.id).join(",")}`;
}

export function CheckoutPage() {
  useTitle("Checkout");
  const { reference } = useParams();
  const navigate = useNavigate();
  const { data: booking, error, reload } = useGet<Booking>(`/bookings/${reference}`);
  const now = useServerNow(250);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const expiredHeading = useRef<HTMLHeadingElement>(null);

  const left = booking ? booking.hold_expires_at - now : 0;
  const expired = booking !== null && (booking.status === "expired" || (booking.status === "held" && left <= 0));
  useEffect(() => {
    if (expired) expiredHeading.current?.focus();
  }, [expired]);

  if (error) return <ErrorPanel message={messageOf(error)} retry={reload} />;
  if (!booking) return <Loading label="Loading your hold" />;

  if (expired) {
    return (
      <div className="state">
        <h1 ref={expiredHeading} tabIndex={-1}>
          Your hold has ended
        </h1>
        <p>
          The time to pay ran out, so {listOf(booking.seats.map((s) => s.id))} went back on sale. Nothing was
          charged for an unpaid hold. If the seats are still free, you can hold them again.
        </p>
        <div className="actions">
          <Link className="button primary" to={sameSeats(booking)}>
            Try the same seats
          </Link>
          <Link className="button" to={`/events/${booking.event.id}`}>
            Choose other seats
          </Link>
        </div>
        {booking.awaiting_payment && (
          <p>
            Did you pay just before the end? <Link to={`/bookings/${booking.reference}`}>Follow the payment</Link>
          </p>
        )}
      </div>
    );
  }
  if (booking.status !== "held") return <Navigate to={`/bookings/${booking.reference}`} replace />;

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    try {
      await action();
    } catch (reason) {
      setProblem(messageOf(reason));
      setBusy(false);
      reload();
    }
  };
  const pay = () =>
    run(async () => {
      const { pay_url } = await post<{ pay_url: string }>(`/bookings/${booking.reference}/pay`);
      window.location.assign(pay_url);
    });
  const release = () =>
    run(async () => {
      await post(`/bookings/${booking.reference}/release`);
      await navigate(sameSeats(booking));
    });

  const total = booking.hold_expires_at - Date.parse(booking.held_at);
  const note = couponMessage(booking.price, booking.coupon);
  return (
    <div className="page narrow">
      <h1>Checkout</h1>
      <div className={`countdown ${left < 60_000 ? "hurry" : ""}`}>
        <p>
          <strong role="timer" data-testid="countdown">
            {clock(left)}
          </strong>{" "}
          left to pay for these seats
        </p>
        <div className="bar" aria-hidden="true">
          <i style={{ transform: `scaleX(${Math.min(1, left / total)})` }} />
        </div>
        <p className="sr-only" role="status">
          {left < 60_000 ? "Less than one minute left." : ""}
        </p>
      </div>
      {booking.payment_status === "failed" && (
        <Notice tone="warn">The payment did not go through. Your seats are still held, so you can try again.</Notice>
      )}
      <section className="panel">
        <h2>{booking.event.name}</h2>
        <p>{eventTime(booking.event.starts_at, booking.event.timezone)}</p>
        <ul className="lines">
          {booking.seats.map((seat) => (
            <li key={seat.id}>
              <strong>{seat.id}</strong> <span>{seat.section}</span> <span>{bdt(seat.price)}</span>
            </li>
          ))}
        </ul>
        <PriceBreakdown price={booking.price} />
        {note && <p className="hint">{note}</p>}
        <p className="hint">The price is fixed until the hold ends.</p>
      </section>
      {problem && <Notice tone="warn">{problem}</Notice>}
      <div className="actions">
        <button className="button primary" disabled={busy} onClick={() => void pay()}>
          Pay {bdt(booking.price.payable)}
        </button>
        <button className="button" disabled={busy} onClick={() => void release()}>
          Give the seats back
        </button>
      </div>
    </div>
  );
}
