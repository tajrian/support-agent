# Load test

Run on 26 Dec 2026, 01:01 PM (Dhaka) with `python load_test.py` against https://15-252-89-111.sslip.io, over HTTP, with the unmodified payment mock.

**Everything passed.**

40 different messages and 10 repeats were sent at the same moment. Then two people clicked on every refund at the same moment.

| Check | Result | Seen |
|---|---|---|
| Every message got a reply | Passed | HTTP {200: 50} |
| Repeated messages were handled once | Passed | 40 handled, 10 recognised as repeats |
| A repeat got the same reply | Passed | 10 messages sent twice |
| One refund per order | Passed | 20 requests, plus repeats, for 15 orders opened 15 refunds |
| Only one of two clicks counted | Passed | 15 refunds, each clicked by two people |
| Every refund finished | Passed | 14 paid, 1 rejected, after 4 seconds |

## Time for a reply, with 50 at once

| | |
|---|---|
| In the middle | 766 ms |
| 95 of 100 are faster than | 834 ms |
| Slowest | 839 ms |
| All 50 answered in | 846 ms |

No real AI is connected, so its time is not included. Customers will wait longer once it is.

## Compared with the payment service

It is closed to the internet, so this was checked on the server after the run: 14 refunds paid in
our records, 14 payments in the payment service, for the same 14 orders and amounts. No order was
paid twice. The payment service returned 4 errors during the run.
