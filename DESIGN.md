# Design

The AI understands the message, picks one action from a fixed list and answers
general questions.
Ordinary code decides whether that action is allowed.
Two rules come before everything else: never show one customer or brand
another's data, and never pay a refund twice. When unsure, a human decides.

## Ground rules

Every request ends in one of three ways: do it, refuse, or human.

**Who is asking**
1. Brand and phone come from the message's `tenant` and `from` fields, never
   from its text. We assume the messaging channel fills these in honestly.
2. The order must match brand, order number and phone. If not, refuse and
   reveal nothing, not even that the order exists. A refund request goes to a
   human, who contacts the phone number saved with the order. The chat never
   changes that number.

**Is the data usable**

3. Missing status, negative total or impossible date: human, for any change
   or refund. If a customer asks about an order with no status, human too.
   Slash dates are read day first, like the rest of the file. If a date the
   customer gives doesn't match their order, ask them to check the date again.

**Cancel and address change**

4. ByteKart: allowed before shipping, refused after.
5. GreenLeaf: cash-on-delivery orders can be cancelled before delivery.
6. Anything a brand's policy does not cover: human.
   We ask the customer to confirm first, and act only if their next message agrees. The rules
   are checked again then. Each cancel or address change also creates a staff task, because
   we only change our own records and the parcel must still be stopped or redirected.

**Refunds**

The same rules bind the AI and staff. A person only approves or rejects what the rules
allow. A refund reaches the approval list only if it can be approved. The rules are checked
again at the click, with the order locked.

7. Cash on delivery that was not delivered, also if cancelled: refuse, because no money was
   taken. For a paid order that has not shipped, we ask the customer to cancel first. A paid
   order that has shipped but is not delivered can't be refunded, and we say why. With no
   status or no valid total, it goes to the "Needs help" list, which has no approve button.
   Where a brand's policy is silent, staff may cancel an order that has not shipped. The
   refund then goes to the approval list.
8. Returns and damage claims: human, because the item's condition can't be
   checked. If the dates show the claim is in time, tell the approver.
9. Order already cancelled before we handled it: human, because it may already
   have been refunded.
10. Above BDT 2,000: human approval, always.
11. One refund per brand and order, ever.

**Always**

12. Never state a warranty length for ByteKart.
13. A customer who asks for a human gets one.
14. When handing over, ask at once for everything the human needs to decide,
    and say what happens next. Promise no outcome, and give a time only if the
    brand has set one.

**The one automatic refund** (our choice, the policies don't spell it out)

15. When the policy lets us cancel a prepaid order, we cancel it ourselves, and
    it is BDT 2,000 or less, refund it without approval. Today that means
    ByteKart before shipping; other brands' prepaid cancels go to a human.

## How a message is handled

1. Code finds the customer's orders by brand and sender phone, never by a phone in the text.
2. The AI gets the message, those orders, the policy, our rules, and what our code would do
   with each order. It returns one action: `lookup`, `cancel`, `address_change`,
   `refund_request`, `handover`, `unclear` or `none`, with the order number and new address if there are any.
3. Code checks the action again on current data, runs it, and saves it together with the reply.
4. Every action has its own fixed replies in English, Bangla and Banglish, written from what
   was saved. The AI's words are used only for general questions (`none`), after a check. If
   the check fails, a human answers.
5. If the AI is slow, down or its answer makes no sense, the message goes to a human.

If a message is too vague to understand, we ask once for the order number and the problem.
If the next message is still unclear, it goes to a human.

An address must be the customer's own words, so the AI can't invent one.
A small keyword list still answers simple questions until a real AI is connected.

## Dangerous messages

- A message that looks like an attack never reaches the AI. The customer gets a neutral reply
  that doesn't say why, and it is written to the audit log.
- Three from one customer within an hour open one security alert on the support page.
- After 20 messages in 10 minutes, that customer's messages go to a human without the AI.
- One blocked message is not an incident. Leaked data or a large attack is.

The numbers are our choice.

## Tables

| Table | Holds | Safety rule |
|---|---|---|
| `orders` | Cleaned orders, with problem flags | Key: brand + order number |
| `addresses` | Each address a customer gave; an order points to one | Never edited; an order can only point to its own customer's address |
| `messages` | Each message and its reply | Brand + `event_id` is unique |
| `cases` | Work for a human: waiting for customer, ready, closed | One open request per order; each cancel or address change is its own task |
| `refunds` | Amount, state, fixed key, attempts, who decided | One per brand and order |
| `policies` | Versions of each brand's rules with start dates | Old versions are kept |
| `audit_log` | Who or what decided, from which inputs, when | Only added to |

`seq` is used only for ordering. It can't identify a message: `e07` and `e09`
share a brand, phone and `seq`. A late, older instruction never overrides a
newer one; it goes to a human.

## Refund states

| State | Meaning | Next |
|---|---|---|
| `awaiting_decision` | A human must approve or reject | `queued`, `rejected` |
| `queued` | Ready to send | `sending` |
| `sending` | Saved before the payment service is called | `paid`, `queued`, `needs_human` |
| `paid` | Confirmed | none |
| `settled_by_hand` | A person found it unpaid and settled it outside this system | none |
| `rejected` | A human said no | none |
| `needs_human` | We can't tell whether it was paid | a human settles it |

- Before every send, ask `GET /refunds`. If it is already there, never send.
- Clear failure (429, 500, or no connection) and no earlier unclear attempt:
  back to `queued`, for a limited number of tries.
- Unclear result (timeout, crash): ask `GET /refunds`. Found means `paid`.
  Empty means `needs_human`. It is never sent again automatically.
- Approval only works while the state is `awaiting_decision`, so a second
  approver sees "already decided".

## What people see

The webhook waits a few seconds for the refund result, then replies either way.

| State | Customer is told | Support page shows |
|---|---|---|
| `paid` | Refunded, with order, amount and reference | Closed, with history |
| `queued`, `sending` | Your refund is being processed, no need to ask again | In progress |
| `awaiting_decision` | A person is reviewing it; what we still need from you | The order, why a person decides, and approve or reject. If the order changed and can no longer be refunded: why, and no approve button |
| `needs_human` | Your refund is being processed and our team is checking it | What happened, and how to settle it |
| `rejected` | Not approved, with the reason | Closed, with history |

- For `needs_human`, the page shows each attempt, its time and result, and what
  `GET /refunds` said. Staff check the payment records, then choose "was paid"
  or "was not paid, settled by hand", with a note. There is no retry button.
- A waiting time is stated only if the brand has set one. Otherwise we give none.
- The webhook can only reply to a message. Later updates are saved as outgoing
  notifications; sending them needs the client's messaging channel. Until then,
  the customer sees the latest status when they next write.

## Follow-ups: no customer is left waiting in silence

- Every open case has a `next_update_at` time, 6 hours ahead by default. Each
  brand can change it.
- When it is reached, the worker saves one customer update, even if nothing has
  changed, and sets the next time. One update per case per time slot, so a
  restart can't create it twice.
- The same moment alerts staff that the case is still open. A second missed
  slot marks it overdue and moves it to the top of the support page.
- Updates due at night wait until morning (default 9 PM to 9 AM, Dhaka time).
- If we are waiting for the customer, send at most two reminders of what is
  missing. The case stays open for staff.
- An update promises the next update, never a result. Closing the case stops
  the follow-ups.

## Queue

Postgres is the queue. The worker saves `sending` with a time limit, calls the
payment service outside any database lock, then saves the result. If it dies,
another worker picks the refund up to check it, not to resend it.

## Evidence

`experiments/design_check.py` compares retry strategies against the unmodified
mock. One run on 23 Dec 2026, 200 refunds per strategy:

| Strategy | Paid twice, service up | Paid twice, service restarts | To human on restart |
|---|---|---|---|
| Retry, no key | 62 | 51 | 0 |
| Retry, same key | 0 | 42 | 0 |
| Check, then retry with key | 0 | 46 | 0 |
| This design | 0 | 0 | 48 |

SQLite stood in for Postgres in the database checks. Worker crashes, message
order, data isolation and load are not tested yet.

## Growth

Now: brand on every table and lookup, no state in the web service, workers that
share the queue, and indexes on common lookups. Later, in the architecture
document: a partitioned broker, archiving, read copies and per-brand limits.
