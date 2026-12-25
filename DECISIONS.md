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
