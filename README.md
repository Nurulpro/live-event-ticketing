# Live event ticketing

Customers choose seats on a live map, hold them for 8 minutes, and pay through a fake gateway. Organizers see sales
reports. Django, DRF, Channels and Celery on PostgreSQL and Redis, with a React and TypeScript frontend.

**Live demo:** https://eventticketing.onaturalbd.com (accounts below, payments are fake)

![Seat map](docs/screenshots/seat-map-desktop.png)

[DECISIONS.md](DECISIONS.md) · [ANSWERS.md](ANSWERS.md) · [PERFORMANCE.md](PERFORMANCE.md) · [REVIEW.md](REVIEW.md)

## Run it

```
docker compose up
```

Then open http://localhost:8090. Nothing has to be configured: missing secrets are generated at the first start and kept
in a Docker volume. To set your own, copy `.env.example` to `.env`. `WEB_PORT` changes the port. For a real domain also
set `ALLOWED_HOSTS`, `COOKIE_SECURE=1` and, behind an HTTPS proxy, `CSRF_TRUSTED_ORIGINS`. The live demo runs with the files in
[deploy](deploy).

| Account | Role |
|---|---|
| `customer@example.com` | customer, owns the Appendix B bookings |
| `customer2@example.com` | customer |
| `organizer@example.com` | organizer of Dhaka Winter Concert |
| `organizer2@example.com` | organizer of Chattogram Acoustic Night |

The password of all four is `demo-pass-2027`, here and on the live demo. These accounts are public: for a real shop, set
`SEED_PASSWORD` before the first start.

The seeded concert already contains the six Appendix B bookings. For an empty hall, or for a different venue:

```
docker compose exec api sh entrypoint.sh python manage.py load_venue fixtures/venues/dhaka-winter-concert.json --slug empty --organizer organizer@example.com
docker compose exec -T api sh entrypoint.sh python manage.py load_venue - --organizer organizer@example.com < your-venue.json
```

The two files in `backend/fixtures/venues` show the format. Sections, rows, prices, limits, fees, refund tiers and
promotions all come from it.

## Tests

```
./test.sh                          # everything (needs Docker and Node 22)
docker compose run --rm tests      # backend only: TC-01 to TC-20, TC-21 at protocol level, query counts of TC-22
```

| Tests | Where |
|---|---|
| TC-08 to TC-13, seat rules, signature | `backend/tests/test_engine.py` |
| TC-01 to TC-04, TC-14, TC-15 | `backend/tests/test_holds.py` |
| TC-05 to TC-07, TC-15, TC-16 with real parallel connections | `backend/tests/test_parallel.py` |
| TC-13, TC-17 to TC-19, late payments, crash recovery | `backend/tests/test_payments.py` |
| TC-20, sockets | `backend/tests/test_access.py`, `test_realtime.py` |
| TC-22 (queries), Appendix B, another venue | `backend/tests/test_reports.py` |
| TC-22 (under 300 ms on 200,000 bookings) | `manage.py bench_reports`, see PERFORMANCE.md |
| TC-21 with 30 seconds offline, phone, keyboard, expiry | `frontend/e2e/ticketing.spec.ts` |

The browser tests load their own empty events into the running database and leave them there.

## Architecture

```mermaid
flowchart LR
  B[Browser] -->|HTTP, WebSocket| N[web: nginx, React files]
  N --> A[api: Django on uvicorn]
  A -->|locks, constraints| P[(PostgreSQL)]
  A -->|jobs, broadcasts| R[(Redis)]
  R --> W[worker: Celery with beat]
  W --> P
  W -->|signed webhook, retries| A
```

- `ticketing/engine`: seat rules, pricing, refunds and signatures. Pure functions without database or clock.
- `ticketing/services`: the use cases. Every transaction and every lock is here.
- `ticketing/api`, `consumers.py`: REST and WebSocket. Both use the same `visible_events` function for permissions.
- `ticketing/clock.py`: the only place that reads the time. Tests set it with `clock.frozen(moment)`.
- `gateway`: the fake payment provider, with its own tables. It talks to the shop only through the webhook.

PostgreSQL holds the truth. If Redis or the worker stops, holds, expiry and webhooks stay correct: an expired claim
counts as free by its time, tickets are found again by a sweep, and browsers notice a missing version number.

### Modules

| Module | Code | Tests |
|---|---|---|
| Accounts: roles, sign-in, login limit | [accounts](backend/accounts) | [test_access.py](backend/tests/test_access.py) |
| Engine: seat rules, pricing, refunds, signatures | [engine](backend/ticketing/engine) | [test_engine.py](backend/tests/test_engine.py) |
| Venues: JSON loader | [venues.py](backend/ticketing/services/venues.py) | [test_reports.py](backend/tests/test_reports.py) |
| Holds: locks, claims, expiry | [holds.py](backend/ticketing/services/holds.py), [claims.py](backend/ticketing/services/claims.py) | [test_holds.py](backend/tests/test_holds.py), [test_parallel.py](backend/tests/test_parallel.py) |
| Payments: webhooks, tickets, cancellation | [payments.py](backend/ticketing/services/payments.py), [tickets.py](backend/ticketing/services/tickets.py), [cancellations.py](backend/ticketing/services/cancellations.py) | [test_payments.py](backend/tests/test_payments.py) |
| Fake gateway | [gateway](backend/gateway) | [test_payments.py](backend/tests/test_payments.py) |
| Live seat map | [consumers.py](backend/ticketing/consumers.py), [live](frontend/src/live) | [test_realtime.py](backend/tests/test_realtime.py), [seatStore.test.ts](frontend/src/live/seatStore.test.ts) |
| Reports | [reports.py](backend/ticketing/reports.py) | [test_reports.py](backend/tests/test_reports.py) |
| Pages | [pages](frontend/src/pages) | [ticketing.spec.ts](frontend/e2e/ticketing.spec.ts) |

## Database

```mermaid
erDiagram
  Event ||--o{ Section : has
  Event ||--o{ Promotion : has
  Event ||--o{ RefundTier : has
  Section ||--o{ Row : has
  Row ||--o{ Seat : has
  Event ||--o{ Booking : has
  Booking ||--o{ BookingSeat : "price per seat"
  Seat ||--o| SeatClaim : "taken by"
  Booking ||--o{ SeatClaim : owns
  Booking ||--o{ Payment : has
  Booking ||--o{ Refund : has
  BookingSeat ||--o| Ticket : has
  WebhookEvent ||--o{ WebhookDelivery : "received as"
```

Constraints that protect the rules:

| Rule | Enforced by |
|---|---|
| A seat has one holder or owner | primary key of `SeatClaim` is the seat |
| A seat is sold once at a time | partial unique `seat_sold_once` on `BookingSeat` (sold, not cancelled) |
| One hold per Idempotency-Key and account | unique `booking_idempotency_unique` |
| Only legal booking transitions | trigger `booking_transition` |
| `paid_at` fits the status, and the amounts add up | checks on `Booking` |
| An event is processed once | unique `WebhookEvent.event_id` |
| Webhook records are never deleted | trigger `refuse_delete` |
| One successful and one open payment per booking | partial unique indexes on `Payment` |
| One ticket per seat, one refund per payment and reason | unique constraints |

Indexes, apart from the keys:

| Index | For |
|---|---|
| `booking_event_paid (event, paid_at) INCLUDE (payable)`, partial | revenue per day |
| `booking_event_list (event, held_at DESC, id DESC)`, and with `status` | booking list with a cursor |
| `booking_email_trgm`, trigram GIN | search by part of an email |
| `booking_seat_event_sold (event, sold_at) INCLUDE (section)`, partial | seats sold per section |
| `booking_open_holds (hold_expires_at)`, partial | expiry sweep |
| `booking_tickets_missing (id)`, partial | ticket sweep |
| `booking_user_held (user, held_at DESC)` | my bookings, rate limit |

## Sign-in

Server-side sessions, not JWT. The browser keeps only a session id in a cookie that is `HttpOnly` (scripts cannot read
it) and `SameSite=Lax`. Sign-out works at once, there is no token to refresh, and the WebSocket handshake sends the same
cookie. The cost is one database lookup per request and CSRF protection for writes, which Django has built in.

## Trade-offs

- **Sign-in is required to see the map.** This keeps one permission rule for REST and WebSocket. A public map would sell
  better.
- **All seat changes of an event update one version number.** This makes gaps easy to find, but it is a short queue at
  the end of each hold (see D7).
- **The rate limit counts created holds** (10 a minute, per event in the database), not refused attempts.
- **A webhook with a bad signature is only logged.** Storing it would let anybody fill the database.
- **A customer may have several holds at once.** The brief limits the seats per booking, not per person.
- **An unknown or useless coupon does not block a hold.** The page says why it was not used.

## Unfinished

- Refunds for late, double and wrong payments are recorded as due and shown to the organizer. Nothing sends the money
  back, because the fake gateway has no refund call. Refunds for cancelled seats count as paid at once.
- No registration, password reset or ticket email. Tickets are codes on the booking page.
- The seat map loads the whole hall at once. This is fine for some thousand seats, not for the 440,000 of the load test,
  so that event is not listed.
- Bonus: GitHub Actions runs on every push. There is a live demo, but no waiting list.

## Hours spent

_To be filled in by the author._
