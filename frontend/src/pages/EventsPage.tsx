import { Link } from "react-router";
import { messageOf } from "../api";
import { useAuth } from "../auth";
import { ErrorPanel, Loading } from "../components/States";
import { eventTime } from "../format";
import { useGet, useTitle } from "../hooks";
import type { EventInfo } from "../types";

export function EventsPage() {
  useTitle("Events");
  const { user } = useAuth();
  const organizer = user?.role === "organizer";
  const events = useGet<EventInfo[]>("/events");

  if (events.error) return <ErrorPanel message={messageOf(events.error)} retry={events.reload} />;
  if (!events.data) return <Loading label="Loading events" />;

  return (
    <div className="page">
      <h1>{organizer ? "Your events" : "On sale now"}</h1>
      {events.data.length === 0 && (
        <p className="lead">
          {organizer ? "No event belongs to this account yet." : "Nothing is on sale right now. Look again soon."}
        </p>
      )}
      <ul className="events">
        {events.data.map((event) => (
          <li key={event.id}>
            <h2>{event.name}</h2>
            <p>
              {eventTime(event.starts_at, event.timezone)}
              <br />
              {event.venue}
            </p>
            <div className="actions">
              {organizer && (
                <Link className="button primary" to={`/organizer/events/${event.id}`}>
                  Open the dashboard
                </Link>
              )}
              <Link className={organizer ? "button" : "button primary"} to={`/events/${event.id}`}>
                {organizer ? "See the seat map" : "Choose seats"}
              </Link>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
