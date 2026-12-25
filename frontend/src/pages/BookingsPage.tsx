import { Link } from "react-router";
import { messageOf } from "../api";
import { ErrorPanel, Loading } from "../components/States";
import { bdt, eventTime, listOf } from "../format";
import { useGet, useTitle } from "../hooks";
import type { Booking, BookingStatus } from "../types";

export const STATUS_WORDS: Record<BookingStatus, string> = {
  held: "On hold",
  expired: "Expired",
  released: "Given back",
  paid: "Paid",
  cancelled: "Cancelled",
  refund_due: "Refund due",
};

export function BookingsPage() {
  useTitle("My bookings");
  const bookings = useGet<Booking[]>("/bookings");
  if (bookings.error) return <ErrorPanel message={messageOf(bookings.error)} retry={bookings.reload} />;
  if (!bookings.data) return <Loading label="Loading your bookings" />;
  if (bookings.data.length === 0) {
    return (
      <div className="state">
        <h1>No bookings yet</h1>
        <p>Seats that you hold or buy appear here.</p>
        <Link className="button primary" to="/">
          See the events
        </Link>
      </div>
    );
  }
  return (
    <div className="page narrow">
      <h1>My bookings</h1>
      <ul className="booking-list">
        {bookings.data.map((booking) => (
          <li key={booking.reference}>
            <Link to={booking.status === "held" ? `/checkout/${booking.reference}` : `/bookings/${booking.reference}`}>
              <strong>{booking.event.name}</strong>
              <span className={`badge ${booking.status}`}>{STATUS_WORDS[booking.status]}</span>
              <span>{eventTime(booking.event.starts_at, booking.event.timezone)}</span>
              <span>
                {listOf(booking.seats.map((seat) => seat.id))}, {bdt(booking.price.payable)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
