# Decisions

## Checkpoints

### C1 - What to lock for E-1, E-2 against E-4, E-5

If each request locks only its own seats, the two lock sets do not overlap, so neither waits. Both read row E as
empty, both conclude that E-3 still has a free neighbour, and both commit. Every single request was valid, but the
result is not: E-3 is now alone. This is write skew: the rule depends on seats that neither request wrote.
The rule's real scope is the row, so I lock the `Row` record (`SELECT ... FOR UPDATE`) of every row in the selection,
always in id order so that two requests cannot deadlock. The second request waits, then reads the first one's
claims and gets the lonely-seat violation. Rows that nobody selected stay unlocked, so other rows sell in parallel.

### C2 - Money and rounding

A float is binary, so 0.1 BDT has no exact representation: `0.1 + 0.2 == 0.3` is false and `round(2.675, 2)` gives
2.67. Small errors move a half-up tie to the wrong side, and totals then differ from the sum of their parts. All
amounts are therefore integer poisha, and a percentage is integer basis points: `(amount * bps + 5000) // 10000`.

TC-11 by hand, for Z = 4 SILVER seats before 1 January:

- Gross 4 x 1,275.00 = 5,100.00. Early bird 12% = 153.00 a seat, 612.00 in total. Subtotal 4,488.00.
- Group 8% = 359.04 exactly. The coupon needs 5,000.00, so it is out. Net = 4,128.96, which is 412,896 poisha.
- Service fee 2.5% = 10,322.4 poisha. The rest is .4, below a half, so it rounds **down** to 10,322 = 103.22.
- VAT 5% of 412,896 + 10,322 = 423,218 is 21,160.9 poisha. .9 rounds **up** to 21,161 = 211.61.
- Sum 423,218 + 21,161 = 444,379 poisha = 4,443.79, and the payable rounds half-up to 4,444 BDT.

### C3 - Crash after the commit, before the answer and before the ticket job

1. The transaction is complete: the event, the payment, the sold seats and the status `paid` are stored together.
2. The gateway gets no answer, so it plans a retry. The retry has a new timestamp and signature and the same `event_id`.
3. The retry finds the stored event with `processed_at` set. It adds a delivery record, changes no state, and sees
   that `tickets_issued_at` is empty, so it queues the ticket job. It answers 200 and the gateway stops.
4. If no retry comes either, the worker's sweep looks every 30 seconds for paid bookings without `tickets_issued_at`.
5. If both queue the job, the booking lock lets one run at a time and the second finds nothing to do. One ticket per
   seat is also a unique constraint.
6. Open seat maps missed the broadcast. The version in the database is higher than theirs, so their next sync (within
   8 seconds) loads a new snapshot.

The tests are `test_c3_crash_before_the_ticket_job` and `test_ticket_job_twice_at_once`.

### C4 - Why page 5,000 is slow, even with an index

With `OFFSET 124975` PostgreSQL has to walk 124,975 index entries and rows only to throw them away. The index gives
the order, but it cannot jump to the n-th entry, so the cost grows with the page number. I use a cursor instead: the
last row's `(held_at, id)` goes into the next request, and the index starts right there. On the test data this is
0.1 ms and 7 buffers against 29 ms and 15,159 buffers. The price is that there is no "go to page 5,000" button, only
next and previous. The total has the same problem, so counting stops at 10,000 and the page says "more than 10,000".

## Decision points

### D1 - What makes a double sale impossible

A mix, with a constraint as the final word. `SeatClaim` has the seat as its primary key, so a second hold or sale of
a seat cannot be stored, whatever the code does. A partial unique index on `BookingSeat` (sold and not cancelled) says
the same about the sales history. Row locks come before that, because the lonely-seat rule needs a stable row and
because a wait gives a clean 409 instead of a constraint error. I rejected `SERIALIZABLE`: it would also be correct,
but under exactly the load that matters many transactions fail and must be retried, and every code path needs that
retry loop. Expiry cannot be part of a constraint, since an index cannot look at the clock, so the next hold removes
an expired claim while it has the row lock.

### D2 - One seat out of the last pair

The rule should not block a customer who has no alternative. It exists to protect seats that could be sold together,
but here it would leave two seats empty to avoid leaving one. So a single seat out of a pair is allowed when no
single seat in the same section can be booked under the plain rule. That is the case exactly when every free block of
the section has two seats, because a block of one is already lonely and a block of three or more has a legal end
seat. I look at the section and not at the whole hall, so nobody is told to buy a VIP seat instead of a SILVER one.
In TC-02 and TC-03 other seats are available, so the rule still applies there.

### D3 - Payment one minute after the hold expired

If every seat is still free, the customer gets the booking at the price of the hold: they paid, and nobody loses
anything. If somebody else holds or owns even one of the seats, the new owner keeps it. The whole booking then becomes
`refund_due`, and a refund for the full amount is recorded with the reason. I do not hand over a part of the seats,
because a group that wanted three seats has not agreed to two. In the first case the customer sees "Paid" and the
tickets. In the second case the page says that the seats were gone, how much we owe them, and that they do not have to
do anything. The organizer sees the same payment under "Payments that need attention".

### D4 - Booking states

| From | To | When |
|---|---|---|
| (new) | `held` | the hold is created |
| `held` | `paid` | a valid `payment.succeeded` |
| `held` | `expired` | the time is over (written down by the worker) |
| `held` | `released` | the customer gives the seats back |
| `held`, `expired` | `refund_due` | paid late, and the seats are gone |
| `expired` | `paid` | paid late, and the seats are still free |
| `released` | `refund_due` | paid after giving the seats back |
| `paid` | `cancelled` | the last seat is cancelled |

`cancelled` and `refund_due` are final. A trigger in PostgreSQL refuses every other change, also from a shell or from a
future piece of code. In the application each change happens under a lock on the booking, so two events cannot both
start from the same old state. A check constraint adds that `paid_at` is set exactly for `paid` and `cancelled`.
A hold that is over but not yet swept is shown and treated as expired everywhere.

### D5 - The seat map on a small phone

First come the three facts that narrow the choice: section, price and how many seats are free. Then comes "Best 2
together", because most people want good neighbouring seats and not a specific number. The server picks them near the
front and the middle, and never against the seat rules. On a phone one section is open at a time with 40 px seats. The
row scrolls sideways from its middle and the row letter stays in place. Selection, price and the hold button stay at
the bottom, within reach of the thumb, and warn about a lonely seat before the customer presses Hold. The idea I tried
and dropped was to fit the whole hall into the width of the phone: with 15 seats in a row a seat was 18.7 px wide at
360 px, too small to hit and with unreadable numbers. Each state has its own sign and outline: a tick, dots on a
dashed striped seat, a cross without a number, and a star.

![Seat map on a phone](docs/screenshots/seat-map-mobile.png)
![Seat map on a desktop](docs/screenshots/seat-map-desktop.png)

### D6 - Twenty missed messages

Every seat change raises `seat_version` of the event by one inside its transaction, and the message carries that
number. The browser notices in three ways: the socket sends the current version when it connects, a sync message asks
for it every 8 seconds, and a normal message with a number that is not the next one shows a gap. It then loads one
snapshot instead of 20 old messages. A snapshot is small, and it is right however long the gap was. Messages that
arrive while the snapshot loads wait, and only the newer ones are applied after it. A socket that does not answer a
sync within 4 seconds is closed and opened again, because a browser can take minutes to notice a dead network.

### D7 - 20,000 people in one minute

I have not load-tested this; it is an estimate from the design. 20,000 openings are about 330 a second, each with a
session lookup, the layout, a snapshot and a socket. The API processes and the 45 database connections of their pools
fill up first, long before PostgreSQL itself is the limit. After that the broadcast hurts: every change goes to 20,000
sockets, and a gap makes many browsers ask for a snapshot at the same time. I would change this, in this order:

1. Cache the layout (it never changes) and the snapshot (for a second, by version) in Redis, and serve the layout from
   a CDN. This removes most of the database work.
2. Run the sockets in their own processes and scale them apart from the API. Add PgBouncer in front of PostgreSQL.
3. Collect the changes of about 250 ms into one message, and spread the snapshot requests over a few seconds.
4. Put a waiting room in front of the sale, which lets people in at the rate that the holds can take.
5. Only then look at the write path. All holds of an event update its `seat_version`, so they queue there for a moment.
   If that is measurable, count versions per section.
