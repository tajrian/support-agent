# Load test

Run on 27 Dec 2026, 02:12 AM (Dhaka) with `python load_test.py` against http://127.0.0.1:8200, over HTTP, with the unmodified payment mock.

**Everything passed.**

40 different messages and 10 repeats were sent at the same moment. Then two people clicked on every refund at the same moment.

| Check | Result | Seen |
|---|---|---|
| Every message got a reply | Passed | HTTP {200: 50} |
| Repeated messages were handled once | Passed | 40 handled, 10 recognised as repeats |
| A repeat got the same reply | Passed | 10 messages sent twice |
| One refund per order | Passed | 20 requests, plus repeats, for 15 orders opened 15 refunds |
| Only one of two clicks counted | Passed | 15 refunds, each clicked by two people |
| Every refund finished | Passed | 12 paid, 3 rejected, after 5 seconds |
| No order was paid twice | Passed | the payment service shows 12 payments for 12 orders |
| Paid only if approved, and we know about every payment | Passed | our records compared with the payment service |

## Time for a reply, with 50 at once

| | |
|---|---|
| In the middle | 2,382 ms |
| 95 of 100 are faster than | 3,404 ms |
| Slowest | 3,424 ms |
| All 50 answered in | 3,428 ms |

**A real AI read the messages.** Answered by claude-haiku-5-5: 40. No usable AI answer: 0 (these get a safe fixed reply or a person).
