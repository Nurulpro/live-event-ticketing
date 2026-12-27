# Review of the code in Appendix D

**I would not approve this.** Anyone can hold seats as somebody else, the same seat can be sold twice, and the sales
report is open to SQL injection.

The line numbers count the lines of Appendix D from the first `@api_view` as line 1, with wrapped calls as printed.

```
 1  @api_view(["POST"])
 2  def create_hold(request, event_id):
 3  user = User.objects.get(id=request.data["user_id"])
 4  seats = Seat.objects.filter(id__in=request.data["seats"])
 5  for seat in seats:
 6  if Hold.objects.filter(seat=seat, expires_at__gt=...).exists():
 7  return Response({"error": "Seat taken"})
 8  Hold.objects.create(seat=seat, user=user,
 9  expires_at=datetime.now() + timedelta(minutes=8))
10  broadcast_seat(event_id, seat.id, "HELD")
11  total = sum(float(s.section.price) for s in seats)
12  return Response({"total": round(total * 1.05, 2)})
13  @csrf_exempt
14  def payment_webhook(request):
15  body = json.loads(request.body)
16  expected = hmac.new(SECRET, json.dumps(body).encode(), ...)
17  if expected == request.headers["X-Signature"]:
18  booking = Booking.objects.get(payment_ref=...)
19  booking.status = "PAID" if ... else "FAILED"
20  booking.save()
21  send_ticket_email(booking)
22  return HttpResponse("ok")
23  @api_view(["GET"])
24  def sales_report(request, event_id):
25  day = request.GET["date"]
26  with connection.cursor() as cur:
27  cur.execute(f"SELECT id FROM booking WHERE event_id = ...
28  f"AND created_at::date = ...
29  ids = [r[0] for r in cur.fetchall()]
30  rows = []
31  for booking in Booking.objects.filter(id__in=ids):
32  rows.append({"customer": booking.user.email,
33  "seats": [s.seat.label for s in booking.seats.all()],
34  "total": booking.total})
35  return Response(rows)
```

## Problems, most serious first

### 1. Two customers can hold the same seat (lines 6-9)
The check and the insert are two steps, with no lock and no constraint. Customers A and B press Hold for C-1 at the same
time. Both `exists()` calls say no, both rows are inserted, and both pay.
**Fix:** one transaction that locks the seat's row in the hall (`select_for_update`, in a fixed order), and a unique
constraint on the active claim of a seat.

### 2. The client says who it is (line 3)
`user_id` comes from the request body. Anyone can send `{"user_id": 7, ...}` and create holds for customer 7, or block
the whole hall under other names. The view also never asks for a sign-in.
**Fix:** require authentication and use `request.user`.

### 3. SQL injection in the report (lines 25-28)
`date` goes straight into the SQL. `?date=2027-01-01' OR '1'='1` returns the bookings of all events, and a `UNION` or
`pg_sleep` goes further.
**Fix:** parse the date and pass parameters: `cur.execute("... WHERE event_id = %s AND ...", [event_id, day])`.

### 4. Anyone can read the sales of any event (lines 23-35)
There is no sign-in, no role check and no owner check. A customer who calls the report of event 5 gets the email
addresses and purchases of everybody.
**Fix:** organizers only, and load the event through `Event.objects.filter(organizer=request.user)`, with 404 otherwise.

### 5. A late or repeated event overwrites a paid booking (lines 18-20)
The status is set without looking at the current one. `payment.failed` that arrives after `payment.succeeded` turns a
paid booking into FAILED. If two events run in parallel, the last `save()` wins, and it writes back every column.
**Fix:** store each `event_id` under a unique constraint, lock the booking, and allow only legal transitions.

### 6. The paid amount is never compared (line 19)
The body has an `amount`, but nobody reads it. A payment of 1 BDT for a booking of 7,220 BDT is confirmed as PAID.
**Fix:** compare it with the payable. If it differs, do not confirm, and record the reason for the organizer.

### 7. A payment is accepted although the seats are gone (lines 18-20)
Nothing checks the hold. A hold expires, someone else buys C-1, then the first payment arrives, and C-1 has two paid
owners.
**Fix:** check the claims under a lock. If the seats are taken, mark the payment for refund.

### 8. The signature covers a re-created body, not the received one (line 16)
`json.dumps(json.loads(body))` adds spaces after `:` and `,`. The gateway signs `{"event_id":"evt_1001",...}` without
spaces, so correct webhooks never match. The timestamp is also not part of the signed text, which the gateway puts in
front of the body.
**Fix:** `hmac.new(SECRET, timestamp + b"." + request.body, sha256)`, before any parsing.

### 9. A rejected webhook answers 200 (lines 17 and 22)
With a wrong signature the code skips the block and answers "ok". Together with problem 8, the gateway believes that
every payment was delivered and never retries: the customer has paid and the booking stays unpaid.
**Fix:** answer 401 for a bad signature, and 2xx only after the event is stored.

### 10. Old webhooks can be replayed (lines 14-17)
`X-Timestamp` is ignored. Someone who has recorded one valid `payment.succeeded` request can send it again next week,
for example after the booking was cancelled, and it is PAID again.
**Fix:** sign the timestamp, reject more than 5 minutes difference, and process each `event_id` once.

### 11. A hold is not all or nothing (lines 5-10)
Each seat is saved on its own. If C-1 and C-2 are free and C-3 is taken, the customer sees "Seat taken", but C-1 and C-2
stay blocked for 8 minutes and other customers have already seen them as held.
**Fix:** check all seats first and insert them in one transaction. Broadcast after the commit.

### 12. Tickets are sent inside the webhook, for every event (line 21)
`send_ticket_email` also runs for `payment.failed`, so a customer without a payment gets tickets. A repeated event sends
them again. If the mail server is slow, the gateway times out and retries, which sends even more.
**Fix:** only on the change to paid, through a background job that is safe to run twice.

### 13. The seats are never checked (line 4)
Seats of another event are accepted, because `event_id` is not in the filter. Unknown ids are dropped silently: for
`[1, 2, 99999]` the customer gets two seats and no error. There is no limit of 6 and no lonely-seat rule.
**Fix:** filter by event, compare the found seats with the requested ones, and check the rules.

### 14. "Seat taken" is a success for the client (line 7)
The answer has status 200 and does not name the seat. A client that checks the status goes on to payment.
**Fix:** 409 with the list of the taken seats.

### 15. The price is wrong (lines 11-12)
Money is a float, and `round` rounds half to even: `round(0.125, 2)` is 0.12. Early bird, discounts and the service fee
are missing, and the total is not stored, so the price can change between the hold and the payment.
**Fix:** integer poisha, one pricing function, and the result saved with the hold.

### 16. The report puts sales on the wrong day (line 28)
`created_at::date` uses the time zone of the database session, normally UTC. A sale on 1 January at 00:30 in Dhaka is
counted for 31 December. The query also ignores the status, so unpaid bookings count as sales.
**Fix:** a range of instants for the business day in Asia/Dhaka, on `paid_at`, for paid bookings.

### 17. The report gets slower with every booking (lines 28 and 31-34)
For each booking it runs one query for the user, one for the seats and one for each seat. With 1,000 bookings of 3 seats
that is about 5,000 queries, and there is no pagination. The cast on `created_at` also prevents the use of a normal index.
**Fix:** `select_related("user")`, `prefetch_related("seats__seat")`, pages, and a range condition.

### 18. `datetime.now()` has no time zone (lines 6 and 9)
With `USE_TZ` on, Django warns and reads the value in its own `TIME_ZONE`. That is only right while the process runs in
the same zone. A process in Asia/Dhaka with `TIME_ZONE = "UTC"` (Windows, or another zone set after the start) writes
holds that last 6 hours longer. No test can set this clock either.
**Fix:** `timezone.now()`, read in one place that tests can control.

### 19. An unexpected webhook crashes and leaves no record (lines 15-18)
A body that is not JSON, a missing `X-Signature` header or an unknown `payment_ref` raises an exception and answers 500.
For the unknown reference the event is correctly signed, so somebody has paid. The gateway repeats it, gets 500 each
time and gives up, and nobody at the shop can see that this money arrived.
**Fix:** 401 or 400 for the first two. Store a signed event with an unknown reference, mark it as such, and answer 200.

### 20. The signature is compared with `==` (line 17)
`==` can stop at the first different character, so the response time says a little about how much of a guess was right.
Over a network this is hard to use, but the safe version costs nothing.
**Fix:** `hmac.compare_digest(expected, signature)`.
