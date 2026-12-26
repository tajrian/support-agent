# Postmortem: refunds paid twice on 18 December

**In short:** between 02:02 and 02:27, 12 of 60 orders were refunded twice. That is **BDT 16,510**
too much. There were two separate causes. The old system can do it again until it is changed.

## Which orders

| Cause | Orders (BDT) | Extra paid |
|---|---|---|
| A. We stopped waiting too early | ORD-3004 (820), 3013 (1,600), 3022 (1,450), 3031 (1,900), 3040 (820), 3049 (820), 3058 (1,450) | 8,860 |
| B. Two workers paid the same refund | ORD-3007 (1,900), 3020 (1,600), 3033 (1,900), 3046 (1,600), 3059 (650) | 7,650 |
| **Total** | **12 orders** | **16,510** |

**How sure we are:** for B, the log shows both payments confirmed. For A, it shows only the second.
We count the first because the provider says it completes slow requests.

## What happened

**A, for example ORD-3004.** At 02:02:41 we asked for the refund and waited 5 seconds. The provider
answers slow requests after about 8 seconds, and still pays. We took the silence for a failure and
asked again at 02:02:47.

**B, for example ORD-3007.** Worker 1 took the message at 02:04:08, and the AI needed 41 seconds.
After about 30 seconds the queue thought worker 1 was dead and gave the message to worker 2, which
paid at 02:04:45. Worker 1 was only slow. It paid again at 02:04:52.

## Root causes

1. **Nothing recorded that a refund had been sent.** No refund was saved first, and no fixed key told
   the provider that a second request was the same refund. This is behind both A and B.
2. A timeout was treated as a failure. It only means we don't know.
3. We waited 5 seconds for a provider that can take 8.
4. The queue gave the message away after 30 seconds, while the AI could take 41. Nobody extended it.
5. Worker 1 did not check that the message was still its own before paying.
6. Nothing compared payments with orders, so finance found it and not us.

## Immediate fix, the same day

1. Pause automatic refunds. A person checks the provider's list before each one.
2. Engineers look up the 12 orders at the provider and give finance the confirmed list.
3. Finance decides whether to ask for the money back. Nobody contacts a customer before step 2.

## So that it doesn't happen again

| Change | In the new system |
|---|---|
| One saved refund per brand and order, before any payment | Built, enforced by the database |
| One fixed key per refund, sent every time | Built |
| After an unclear answer, check and never pay again. If still unclear, a person decides | Built |
| A worker that was too slow loses the refund and can't pay it | Built |
| The AI finishes before a refund is created, so it can't delay a payment | Built |
| Compare our refunds with the provider's every day, and alert on a difference | Not built yet |

Longer waits alone would only make this rarer. In our crash tests we killed the worker again and
again, and made the provider forget its records. No order was paid twice.
