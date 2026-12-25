# Answers

All values are printed by one command, which runs the real engine, services and reports in a transaction and rolls it
back:

```
docker compose exec api sh entrypoint.sh python manage.py answers
```

The same values are asserted in `backend/tests/test_reports.py` (Q1, Q2, Q4, Q5) and `backend/tests/test_engine.py`
(Q6, Q7).

## Q1 - Payable

| Booking | Payable (BDT) | Discount | Coupon |
|---|---:|---|---|
| B1 | 7,508 | none | not entered |
| B2 | 7,808 | P2 group | P2 (633.60) is larger than STAGE15 (600.00) |
| B3 | 3,623 | none | subtotal below 5,000 |
| B4 | 4,117 | none | subtotal below 5,000 |
| B5 | 7,910 | P2 group | expired |
| B6 | 20,444 | P2 group | not entered |
| **Total** | **51,410** | | |

## Q2 - Revenue per business day (Asia/Dhaka)

| Day | Bookings | Revenue (BDT) |
|---|---|---:|
| 2026-12-30 | B1 | 7,508 |
| 2026-12-31 | B2, B3 | 11,431 |
| 2027-01-01 | B4 | 4,117 |
| 2027-01-02 to 2027-01-09 | none | 0 each day |
| 2027-01-10 | B5, B6 | 28,354 |

Grouped by UTC date, **B2, B4 and B5** would land one day too early (30 December, 31 December and 9 January). They were
paid at or after 18:00 UTC, which is already the next day in Dhaka.

## Q3 - B5 step by step

B5 is D-5, D-6, D-7 (GOLD) and H-8 (SILVER) at 2027-01-09T18:00:00Z, which is 10 January 2027, 00:00:00 in Dhaka.

| Step | Working | Result (BDT) |
|---|---|---:|
| Gross | 3 x 2,250.00 + 1,275.00 | 8,025.00 |
| Early bird | ended on 1 January | 0.00 |
| Subtotal | | 8,025.00 |
| Group (4 seats) | 8% of 802,500 poisha = 64,200 exactly | 642.00 |
| Subtotal - discount | | 7,383.00 |
| Service fee | 2.5% = 18,457.5 poisha, half-up 18,458 = 184.58, above the maximum | 150.00 |
| VAT | 5% of 753,300 poisha = 37,665 exactly | 376.65 |
| Sum | 7,383.00 + 150.00 + 376.65 | 7,909.65 |
| Payable | rounded half-up to whole BDT | **7,910** |

The subtotal is high enough for STAGE15, but the coupon is only valid *before* 10 January 2027, 00:00. B5 was held at
exactly that moment, so it is one second too late.

## Q4 - B2 cancels C-3 and C-4

2027-01-12T13:00:01Z is 19:00:01 in Dhaka. The event starts in 71:59:59, one second less than 72 hours, so the **50%
tier** applies. The net price of each seat is (7,920.00 - 633.60) / 4 = 1,821.60. Half of it is 910.80 a seat, and
**1,821.60 BDT** in total.

## Q5 - Occupancy after Q4

| Section | Sold | Seats | Occupancy |
|---|---:|---:|---:|
| VIP | 8 | 20 | 40.00% |
| GOLD | 5 | 48 | 10.42% |
| SILVER | 7 | 90 | 7.78% |

## Q6 - Fewest single sales until row C is stuck

**4 seats.** For example 1, 4, 7 and 10, sold in this order:

```
X . . X . . X . . X . .
```

Each sale is legal, because it never leaves a free block of one. Afterwards every free block has exactly two seats, and
taking one of them would leave the other alone.

Fewer is impossible. The row is stuck only when no free block allows a sale. A block of three or more always allows its
end seat, because at least two seats stay together. So every free block has at most two seats.
With *s* sold seats there are at most *s* + 1 free blocks, so at most 2(*s* + 1) free seats. For *s* = 3 that is 8, but
12 - 3 = 9 seats are free. A search over every legal order (`fewest_sales_until_stuck`) also gives 4.

## Q7 - Signature

```
122db64ebf4ce33508c07469890222bfa31bc97269f8592d17cc77e9f5589b88
```

OpenSSL gives the same value for `1798700300.` followed by the body.
