# Code review: refund endpoint

File: `fde-data-pack/pr/refund.py`. I read it and did not run it.

**Decision: changes requested. Do not merge.** Any one of problems 1 to 6 can lose money, touch
another customer's order or expose the payment key.

## Main comment

> Thanks for this. Good that you made it a function, so we can reuse it, and that you added an
> approval limit. But the repeated attempts are risky: a customer can be paid twice. We should fix
> that first, then move the key out of the code. We can't merge it until comments 1 to 6 are fixed.

## Must fix before merge

**1. A customer can be paid twice** (lines 12 to 20)

> These repeated attempts are very risky. If the payment service pays but its answer gets lost, the
> code thinks it failed and pays again, up to 3 times. We need to check before every attempt: has
> this order already been refunded? `GET /refunds` tells us.
>
> Checking alone is not enough, because two requests can check at the same moment and both see
> "not refunded". So we should also save one refund row per brand and order **before** calling the
> service, with a unique rule in the database, and send its saved `Idempotency-Key` every time.
> If it is still unclear after an error, stop and give it to a person.

**2. Brands and customers are mixed** (lines 8 and 21)

> `tenant` is only printed. Order numbers repeat between brands: ORD-2001 is a saree at Aurora
> and a monitor at ByteKart. Refunding one marks both as refunded. We also never check that the
> order belongs to the customer who asks.
>
> We should filter every query by brand and customer, and take both from the verified request, not
> from the message text.

**3. The caller decides the amount and the approval** (lines 7 to 11)

> We read `total_bdt` but never use it, so a 500 taka order can be refunded for 50,000. Anyone who
> calls this with `approved=True` skips the approval. Several refunds of 2,000 each also stay
> under the limit.
>
> We should take the amount from our own order, store the approval in the database with who
> approved it and when, and let only signed-in staff create it.

**4. It says "refunded" when nothing was refunded** (lines 17 to 24)

> After 3 failures we still mark the order as refunded and return "ok". The customer is told the
> money is coming, and nobody looks again. I think this happens on every call today: the service
> expects `tenant`, `order_id` and `amount_bdt`, but we send `order` and `amount`. It answers
> 400, and we ignore that.
>
> We should mark it as refunded only after the service confirms it, stop hiding errors with
> `except: pass`, and fix the field names.

**5. The order number can change the database command** (lines 8 and 21)

> The order number is pasted into the SQL. The value `x' OR '1'='1` would mark every order of
> every brand as refunded. We should pass it as a parameter:
> `execute("... WHERE brand = ? AND order_id = ?", (brand, order_id))`.

**6. The payment key is in the code and in the logs** (lines 3 and 23)

> We should not keep the key in the code like this. It should come from the settings, loaded from
> the keys saved where the code runs: `.env` on the server, or the saved secrets in CI. The `.env`
> file must never go into Git.
>
> Line 23 also prints the key on every refund, so we should remove it from there too. This one looks
> like a placeholder. If a real key was ever committed or logged, replace it, because Git keeps
> old versions.

## Should fix

**7. No check that the order can be refunded** (line 8)

> `row` is never used. A missing order, an unpaid cash order, or one that is still on its way
> goes straight to payment. We should stop unless the order exists, was paid, and its status allows it.

**8. No time limit on the payment call** (line 14)

> `requests` waits forever by default, so one stuck call blocks us. We should set a timeout. But
> number 1 comes first: with a timeout and no fixed key, a late answer becomes a second payment.

**9. Retries are immediate and treat every error the same** (lines 12 to 20)

> A 400 will never work, so we should not retry it. For 429 and 500 we should wait longer each
> time.

## Smaller points

> **10.** We should use whole taka (`int`), not `float`, for money (line 9). Negative amounts pass today.
>
> **11.** One SQLite connection is shared by all threads (line 5), so one request can save
> another's half-finished work. We should open one for each request.
>
> **12.** We should replace `print` with the normal log: refund id, brand and result (line 23).
>
> **13.** `AUTO_LIMIT` has a name, which is good. We should keep it in one shared settings place, so
> that when the limit changes we change it once and not in every file that needs it (line 4).

## Tests I would ask for

1. The service pays but answers late: one payment.
2. Two requests for the same order at the same moment: one payment.
3. The process stops right after paying: one payment after restart.
4. Three failures: the order is **not** marked as refunded, and a person is told.
5. The same order number in two brands: only the right one changes.
6. Above 2,000 without a stored approval: nothing is sent.
