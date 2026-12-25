import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { messageOf, post } from "../api";
import { PriceBreakdown } from "../components/PriceBreakdown";
import { ErrorPanel, Loading, Notice } from "../components/States";
import { bdt, clock, eventTime, listOf } from "../format";
import { useGet, useServerNow, useTitle } from "../hooks";
import type { Booking } from "../types";
import { sameSeats } from "./CheckoutPage";

export function BookingPage() {
  useTitle("Your booking");
  const { reference } = useParams();
  const { data: booking, error, reload, setData } = useGet<Booking>(`/bookings/${reference}`);

  // Only the gateway's message to our server makes a booking paid, so wait for that.
  const ticketsMissing = booking?.status === "paid" && booking.seats.some((s) => !s.cancelled && !s.ticket);
  const waiting = booking !== null && ((booking.awaiting_payment && booking.status !== "paid") || ticketsMissing);
  const every = booking?.status === "expired" ? 5_000 : 1_500;
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(reload, every);
    return () => window.clearInterval(timer);
  }, [waiting, every, reload]);

  if (error && !booking) return <ErrorPanel message={messageOf(error)} retry={reload} />;
  if (!booking) return <Loading label="Loading your booking" />;

  return (
    <div className="page narrow">
      <p className="hint">Booking {booking.reference}</p>
      <h1>{booking.event.name}</h1>
      <p>{eventTime(booking.event.starts_at, booking.event.timezone)}</p>
      <Status booking={booking} />
      <Seats booking={booking} onChange={setData} />
      <section className="panel">
        <h2>Price</h2>
        <PriceBreakdown price={booking.price} />
      </section>
    </div>
  );
}

function Status({ booking }: { booking: Booking }) {
  const now = useServerNow();
  const seats = listOf(booking.seats.map((s) => s.id));
  const again = <Link to={sameSeats(booking)}>Try the same seats again</Link>;
  switch (booking.status) {
    case "paid":
      return <Notice tone="good">Paid. Your tickets are below, one for each seat.</Notice>;
    case "cancelled":
      return <Notice>All seats of this booking are cancelled.</Notice>;
    case "released":
      return <Notice>You gave these seats back. {again}.</Notice>;
    case "refund_due":
      return (
        <Notice tone="warn">
          Your payment arrived after the hold had ended, and the seats were not available any more. We owe you{" "}
          {bdt(booking.price.payable)}. The refund is registered with the organizer and you do not have to do
          anything. <Link to={`/events/${booking.event.id}`}>Choose other seats</Link>.
        </Notice>
      );
    case "expired":
      return booking.awaiting_payment ? (
        <Notice tone="warn">
          The hold ended before the payment was confirmed. If you paid and {seats} are still free, they are yours as
          soon as the confirmation arrives. If somebody else has them, you get all your money back.
        </Notice>
      ) : (
        <Notice tone="warn">
          The hold ended without a payment, so {seats} went back on sale. {again}.
        </Notice>
      );
    case "held":
      if (booking.payment_status === "failed")
        return (
          <Notice tone="warn">
            The payment did not go through. Your seats are held for {clock(booking.hold_expires_at - now)} more.{" "}
            <Link to={`/checkout/${booking.reference}`}>Try to pay again</Link>.
          </Notice>
        );
      if (booking.payment_status === "amount_mismatch")
        return (
          <Notice tone="warn">
            The amount we received is not the amount of this booking, so it is not confirmed. The organizer has been
            informed and the money will be returned.
          </Notice>
        );
      return booking.awaiting_payment ? (
        <Notice>
          Waiting for the payment confirmation. This page updates by itself. Not paid yet?{" "}
          <Link to={`/checkout/${booking.reference}`}>Back to checkout</Link>.
        </Notice>
      ) : (
        <Notice>
          These seats are held for {clock(booking.hold_expires_at - now)}.{" "}
          <Link to={`/checkout/${booking.reference}`}>Go to checkout</Link>.
        </Notice>
      );
  }
}

function Seats({ booking, onChange }: { booking: Booking; onChange: (booking: Booking) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const paid = booking.status === "paid";
  const refund = booking.seats
    .filter((seat) => chosen.includes(seat.id))
    .reduce((sum, seat) => sum + (seat.refund_if_cancelled ?? 0), 0);

  const cancel = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const result = await post<{ refund: number; booking: Booking }>(`/bookings/${booking.reference}/cancel`, {
        seats: chosen,
      });
      setDone(`${listOf(chosen)} cancelled. You get ${bdt(result.refund)} back.`);
      setChosen([]);
      onChange(result.booking);
    } catch (reason) {
      setProblem(messageOf(reason));
    } finally {
      setBusy(false);
      dialog.current?.close();
    }
  };

  return (
    <section className="panel">
      <h2>Seats</h2>
      <ul className="tickets">
        {booking.seats.map((seat) => (
          <li key={seat.id} className={seat.cancelled ? "gone" : ""}>
            <div>
              <strong>{seat.id}</strong> <span>{seat.section}</span>
              <small>
                {seat.cancelled
                  ? `Cancelled, ${bdt(seat.refund ?? 0)} refunded`
                  : seat.ticket
                    ? `Ticket ${seat.ticket}`
                    : paid
                      ? "Your ticket is being prepared"
                      : `${bdt(seat.net_price)} after discounts`}
              </small>
            </div>
            {paid && !seat.cancelled && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={chosen.includes(seat.id)}
                  onChange={(event) =>
                    setChosen(
                      event.target.checked ? [...chosen, seat.id] : chosen.filter((other) => other !== seat.id),
                    )
                  }
                />
                Cancel <span className="sr-only">seat {seat.id}</span>
              </label>
            )}
          </li>
        ))}
      </ul>
      {done && <Notice tone="good">{done}</Notice>}
      {problem && <Notice tone="warn">{problem}</Notice>}
      {paid && (
        <>
          <p className="hint">
            If you cancel now, you get {booking.refund_percent}% of the seat price after discounts. The service fee and
            VAT are not refunded.
          </p>
          <button
            className="button"
            disabled={chosen.length === 0}
            onClick={() => dialog.current?.showModal()}
          >
            {chosen.length ? `Cancel ${listOf(chosen)}` : "Choose seats to cancel"}
          </button>
        </>
      )}
      <dialog ref={dialog} aria-labelledby="cancel-title">
        <h2 id="cancel-title">Cancel {listOf(chosen)}?</h2>
        <p>
          You get {bdt(refund)} back if you do it now. The seats go on sale again at once, and this cannot be undone.
        </p>
        <div className="actions">
          <button className="button danger" disabled={busy} onClick={() => void cancel()}>
            Cancel {chosen.length === 1 ? "the seat" : "these seats"}
          </button>
          <button className="button" onClick={() => dialog.current?.close()}>
            Keep {chosen.length === 1 ? "it" : "them"}
          </button>
        </div>
      </dialog>
    </section>
  );
}
