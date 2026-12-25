# Performance of the reports

## Data and method

`make_big_event` creates 200,000 paid bookings with 400,000 seats, spread over 90 days, for an unlisted event of
440,400 seats. Prices come from the engine. It takes about three minutes, most of it foreign key checks.

`bench_reports` calls every endpoint 15 times through URL routing, session, permission check, SQL and JSON, inside the
backend container. It fails when one request takes 300 ms or more. The numbers are from a Windows PC with Docker
Desktop (4 CPUs) and a warm cache.

```
docker compose exec api sh entrypoint.sh python manage.py make_big_event
docker compose exec api sh entrypoint.sh python manage.py bench_reports --explain
```

## Result

| Endpoint | Before, median (ms) | After, median (ms) | After, slowest of 15 (ms) | SQL queries |
|---|---:|---:|---:|---:|
| Overview | 28.4 | 5.0 | 6.2 | 5 |
| **Revenue per day, 90 days** | **104.7** | **23.6** | 27.7 | 4 |
| Sections, 90 days | 44.4 | 45.1 | 59.9 | 6 |
| Bookings, page 1 (25 rows) | 67.7 | 11.6 | 15.4 | 6 |
| Bookings, page 1 (100 rows) | 76.6 | 21.5 | 25.2 | 6 |
| Bookings, page 5,001 | 47.1 | 13.2 | 48.4 | 6 |
| Bookings, email of one buyer | 59.8 | 29.4 | 34.0 | 6 |
| Bookings, email matches nobody | 55.8 | 5.6 | 6.5 | 5 |
| Bookings, one section | 100.6 | 36.7 | 40.6 | 6 |

Before the change the slowest single request was 309 ms, for revenue per day. The number of queries includes session and
user, and it is the same for 25 and 100 rows. `test_tc22_same_number_of_queries_for_10_and_100_rows` checks that with 10
and 100 bookings.

## The slowest query: revenue per day

### Before

```sql
SELECT (paid_at AT TIME ZONE 'Asia/Dhaka')::date AS day, SUM(payable), COUNT(*)
FROM ticketing_booking
WHERE event_id = 11 AND paid_at >= '...' AND paid_at < '...'
GROUP BY 1
```

```
HashAggregate  (actual time=113.430..113.621 rows=91 loops=1)
  Group Key: ((paid_at AT TIME ZONE 'Asia/Dhaka'))::date
  Buffers: shared hit=5753
  ->  Seq Scan on ticketing_booking  (actual time=0.018..89.667 rows=200000 loops=1)
        Rows Removed by Filter: 16
        Buffers: shared hit=5753
Execution Time: 115.143 ms
```

It reads the whole table, with 22 columns per row, to use two of them. It also converts 200,000 timestamps to a local
date.

### After

```sql
SELECT days.day::date, COALESCE(sales.revenue, 0), sales.bookings
FROM generate_series('2026-09-26'::date, '2026-12-25'::date, interval '1 day') AS days(day)
CROSS JOIN LATERAL (
    SELECT SUM(payable) AS revenue, COUNT(*) AS bookings
    FROM ticketing_booking
    WHERE event_id = 11
      AND paid_at >= days.day::timestamp AT TIME ZONE 'Asia/Dhaka'
      AND paid_at < (days.day::timestamp + interval '1 day') AT TIME ZONE 'Asia/Dhaka'
) AS sales
ORDER BY 1
```

```
Nested Loop  (actual time=0.163..32.020 rows=91 loops=1)
  Buffers: shared hit=1260
  ->  Function Scan on generate_series days  (actual time=0.043..0.054 rows=91 loops=1)
  ->  Aggregate  (actual time=0.350..0.350 rows=1 loops=91)
        ->  Index Only Scan using booking_event_paid  (actual time=0.008..0.224 rows=2198 loops=91)
              Heap Fetches: 10
              Buffers: shared hit=1260
Execution Time: 32.192 ms
```

### What I changed

1. **Covering partial index** `booking_event_paid (event_id, paid_at) INCLUDE (payable) WHERE paid_at IS NOT NULL`. The
   query reads the index only. Alone, this took the endpoint from 105 to 87 ms.
2. **Convert the day edges, not the rows.** Each day becomes a range of instants, so there are 91 pairs of conversions
   and not 200,000, and no hash table. This took it from 87 to 24 ms. Days without sales come out of the same query.

`EXPLAIN ANALYZE` itself adds time per row, which is why the plan shows more than the endpoint needs.

## Other changes

- **Booking list:** `booking_event_list (event_id, held_at DESC, id DESC)` and the same with `status` give the order
  without a sort. A cursor replaces the offset (see C4 in DECISIONS.md), and counting stops at 10,000.
- **Email search:** "contains" cannot use a normal index, so there is a trigram index on `customer_email`. The email is
  copied into the booking, which saves a join.
- **Sections:** `booking_seat_event_sold (event_id, sold_at) INCLUDE (section_id)` does not help for all 90 days:
  PostgreSQL still prefers a parallel scan of the table, and 45 ms is fine. For one week it reads the index only and
  takes 7.5 instead of 30 ms.

## Limits

The index-only scans depend on vacuum. Directly after many writes there are more heap fetches. The report also grows in
line with the sales: with ten times the data I would keep a small table with one total per event and day.
