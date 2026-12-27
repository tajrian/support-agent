# Design

The AI understands the message, picks one action from a fixed list and answers
general questions.
Ordinary code decides whether that action is allowed.
Two rules come before everything else: never show one customer or brand
another's data, and never pay a refund twice. When unsure, a human decides.

This describes what is built today. What is planned is listed only under "Not built yet".

## Ground rules

Every request ends in one of three ways: do it, refuse, or human.

**Who is asking**
1. Brand and phone come from the message's `tenant` and `from` fields, never
   from its text. We assume the messaging channel fills these in honestly.
   `WEBHOOK_SECRET` lets in only callers that know it. It is off now, so the site is easy to test.
2. The order must match brand, order number and phone. If not, refuse and
   reveal nothing, not even that the order exists. A refund request goes to a
   human, who contacts the phone number saved with the order. The chat never
   changes that number.

**Is the data usable**

3. Missing status, negative total or impossible date: human, for any change
   or refund. If a customer asks about an order with no status, human too.
   Slash dates are read day first, like the rest of the file.

**Cancel and address change**

These two come from the brand's policy version. This is version 1:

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
   checked. This is so for any amount.
9. Order already cancelled before we handled it: human, because it may already
   have been refunded.
10. Above BDT 2,000: human approval, always.
11. One refund per brand and order, ever.

**Always**

12. Never state a warranty length for ByteKart.
13. A customer who asks for a human gets one.
14. When a claim goes to a human, ask at once for the proof they need. Always say what
    happens next. Promise no outcome and no time.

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
5. Claude Haiku 5.5 is asked first. If it takes over 8 seconds, is down or its answer makes
   no sense, Gemini 3.1 Flash-Lite is asked. If neither helps, a question about a named order's
   status is answered without an AI and everything else goes to a human.
   At most 20 messages are with one AI at the same moment. The rest wait their turn, inside the
   same 8 seconds.
6. Every call is saved with its AI, time, tokens and cost. The reply's action says which AI
   was used. An AI that fails 3 times in a row is skipped for a minute.

If a message is too vague to understand, we ask once for the order number and the problem.
If the next message is still unclear, it goes to a human.

An address must be the customer's own words, so the AI can't invent one.
Without any AI key, a small keyword list answers simple questions and takes refund
requests. It never cancels an order or changes an address.

## Repeated and out-of-order messages

- Every message is saved before anything else. The same `event_id` again gets the first
  reply, and nothing runs twice. The same id with different content is refused.
- One message at a time per customer. Its reply and its action are saved together.
- `seq` is the order the customer sent them. If an earlier one is missing, we wait up to 3
  seconds for it, then carry on.
- A cancel or address change that arrives after a newer message is not done. It goes to a
  human. Late questions and refund requests follow the normal rules.
- `seq` can't identify a message: `e07` and `e09` share a brand, phone and `seq`.

## When something fails

| What fails | What happens | Customer is told |
|---|---|---|
| Main AI slow (over 8 seconds), down, or its answer makes no sense | The backup AI is asked | The normal reply |
| Both AIs fail, or the daily limit is reached | Nothing is changed. A named order's status is still answered, and a human gets the rest | The status, or that a person has the message |
| AI claims something that isn't true, or writes a phone number or unknown order | The answer is not sent. A human takes over | A person has the message |
| Payment service down | The refund waits and is tried again | It is being processed |
| Payment unclear | Never sent again by itself. A human checks | It is being processed and checked |
| Database down before the message is saved | Nothing is done | Please send it again in a few minutes |
| Database fails after it is saved | The service finishes it by itself | We are still working on it |
| Service or worker killed | Saved messages and refunds are picked up after the restart | The status when they next write |

All of these are told in the customer's language.

## Policy changes

- A version holds the text the AI reads and the rules our code follows: when a prepaid order, a
  cash order and an address may be changed. They change together, so the assistant can't say
  one thing while the code does another.
- Staff add a version with a start date on the support page. No redeploy is needed. It can't
  start in the past, because decisions were already made then.
- The version in force on the day the customer wrote decides. A "yes" is checked again by the
  version on the day of the "yes". When staff cancel an order, today's version counts.
- Versions are never edited or deleted. A newer one with the same start date is a correction
  and wins. If two people save at once, the second is told to look first.
- The version is saved with every reply, refund, cancel and address change. The webhook returns
  it as `policy_version`; the customer's text doesn't mention it.
- No version can change the limits: approval above BDT 2,000, one refund per order, and which
  orders can be refunded at all.
- Version 1 is the client's file. It starts on the latest date written in it.

## Release

- One AWS server in Mumbai runs the same Docker setup as a laptop, with Caddy in front for HTTPS.
  `infra/main.tf` describes it. Only ports 80 and 443 are open. There is no SSH.
- CI runs the tests, crash tests, evaluation and load test on every push. If all pass on `main`,
  it puts that version online. If one fails, the deploy doesn't run.
- GitHub holds no AWS key. Each run on `main` gets access for a short time, and may only add an
  image and run the deploy command on this server.
- The Rollback workflow goes back to the release before, or to a named one.
- Every release is an image with its own tag that can't be overwritten. If a new one doesn't
  become healthy, the old one is put back.
- A rollback changes the code, never the database, so no refund is forgotten.
- The payment mock keeps running during a deploy, because it forgets its refunds on a restart.
- Passwords are made on the server and are never in Git.
- One server means that if it is down, the service is down. There are no database backups yet.

## Dangerous messages

- A message that looks like an attack never reaches the AI. The customer gets a neutral reply
  that doesn't say why, and it is written to the audit log. A real request inside it still
  follows the normal rules.
- The filter can miss a new wording. That is safe, because the AI only ever has this
  customer's own orders.
- Three from one customer within an hour open one security alert on the support page.
- After 20 messages in 10 minutes, that customer's messages are answered without the AI, as if
  it were down. This stops one customer from using up the AI for everyone.
- After $1 in one day (`AI_DAILY_USD`), no AI is asked until midnight in Dhaka. Failed calls
  count too, at a high guess. A few calls already running can go slightly over it.
- After 10 wrong staff logins in 10 minutes, that address must wait. Anything over 1 MB is refused.
- One blocked message is not an incident. Leaked data or a large attack is.

The numbers are our choice.

## Tables

| Table | Holds | Safety rule |
|---|---|---|
| `orders` | Cleaned orders, with problem flags | Key: brand + order number |
| `addresses` | Each address a customer gave; an order points to one | Never edited; an order can only point to its own customer's address |
| `messages` | Each message, its reply, and what the decision was based on: the orders and the last exchange at that moment | Brand + `event_id` is unique |
| `ai_calls` | Each call to an AI, with its result, time and cost | |
| `cases` | Work for a human: open or closed | One open request per order; each cancel or address change is its own task |
| `refunds` | Amount, state, fixed key, attempts, who decided | One per brand and order |
| `policies` | Each version of a brand's text and rules, with its start date and who added it | Only added to |
| `audit_log` | Who or what decided, from which inputs, when | Only added to |

**Explaining a reply.** On the staff site, "Message history" lists the last 50. Each has an
"Explanation" that shows who or what decided it, the policy version, the orders as they were at
that moment, the AI calls with their cost, and when. The refund page shows the same for a refund. Staff see only their own brands.

## Refund states

| State | Meaning | Next |
|---|---|---|
| `awaiting_decision` | A human must approve or reject | `queued`, `rejected` |
| `queued` | Ready to send | `sending`. If the payment service already shows a refund: `paid`, or `needs_human` if it doesn't match ours |
| `sending` | Saved before the payment service is called | `paid`, `queued`, `needs_human` |
| `paid` | Confirmed | none |
| `settled_by_hand` | A person found it unpaid and settled it outside this system | none |
| `rejected` | A human said no | none |
| `needs_human` | We can't tell whether it was paid, or it failed 8 times | `paid` or `settled_by_hand`, chosen by a human |

- Before every send, ask `GET /refunds`. If it is already there, never send.
- Clear failure (429, 500, or no connection) and no earlier unclear attempt:
  back to `queued`, for up to 8 tries.
- Unclear result (timeout, crash): ask `GET /refunds`. Found means `paid`.
  Empty means `needs_human`. It is never sent again automatically.
- Approval only works while the state is `awaiting_decision`, so if two people click at
  once only the first counts. The other sees that someone had already handled it.

## What people see

The webhook replies at once and does not wait for the payment. The customer sees the
refund's latest state when they next write.

Staff log in by name and see only their own brands. Their page has three parts:

- **Approvals**: refunds that can be approved, with the order and why a person decides.
- **Needs help**: everything else for a person, with the order and why it can't be refunded
  now. Staff can cancel an order here if it has not shipped.
- **Other refunds**: payments to check, refunds being paid, and the last 20 closed.

A second page, **Policies**, shows every version and adds new ones.

| State | Customer is told | Support page shows |
|---|---|---|
| `paid` | Refunded, with order, amount and reference | Closed, with history |
| `queued`, `sending` | Your refund is being processed, no need to ask again | In progress |
| `awaiting_decision` | A person is reviewing it; what we still need from you | The order, why a person decides, and approve or reject. If the order changed and can no longer be refunded: why, and no approve button |
| `needs_human` | Your refund is being processed and our team is checking it | What happened, and how to settle it |
| `rejected` | Not approved, with the reason | Closed, with history |
| `settled_by_hand` | Our team settled it directly | Closed, with history |

- For `needs_human`, the page shows each attempt with its time and result. Staff check the
  payment records, then choose "was paid" or "was not paid, settled by hand", with a
  note. There is no retry button.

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

That experiment used SQLite. The service itself is tested on Postgres (`tests/`):

- Real workers killed again and again, and a payment service that forgets everything, with
  120 refunds each: none paid twice.
- 50 messages at once with repeats, two people clicking at once, and messages out of order.
- Other customers and brands asking for an order get the same answer as for one that
  doesn't exist.

`load_test.py` sends 50 messages at once to the running service, then has two people click on
every refund at once, and compares our records with the payment service. The results are in
`reports/load_test.md`, and with the real Claude in `reports/load_test_ai.md`.

`python -m evals.run` checks 36 whole conversations, including all sample messages and our own
attacks: the action, every order and refund, what goes to a person, the language, and that
nothing private is in a reply. A pretend AI answers, and in the attacks it does what the
attacker wants. `tests/test_evals.py` breaks protections on purpose and checks that the
evaluation notices. The results are in `reports/evaluation.md`.

`python -m evals.run claude` asks the real Claude the 34 cases that make sense for it. The last
run passed all 34 for $0.00023 per message (`reports/evaluation_claude.md`). In five more runs
168 of 170 passed. Both misses were `e03`, "how long can I return a kurti?" in Banglish, where
Claude sometimes thinks for over 8 seconds. Gemini is then asked.

`python -m evals.run gemini` asks the backup alone. It passed 24 of 34
(`reports/evaluation_gemini.md`), so it is a backup and not an equal:
- 9 of 42 calls got no answer in 8 seconds. We use its free tier, and Google also reported high
  demand while we tested. Those customers were passed to a person.
- 3 of the 33 answers explained the situation correctly in Gemini's own words, but did not choose
  the action we expected, so our code did not record it.
- No failed case refunded or cancelled anything by mistake.

We also ran the real switch: with Claude unreachable, Gemini handled an order question and a full
cancel and refund. In one of 4 conversations Gemini was too slow as well, and a person got it.
The free tier takes 15 messages a minute, and Google may use them to improve its products. Real
customers need the paid tier.

## Not built yet

- Loading new orders and statuses regularly. The export is loaded once.
- Comparing our refunds with the provider's records every day, with an alert on a difference.
- Telling the customer about a decision before they write again. The webhook can only reply.
- Telling the approver whether a claim is in time. The export has no delivery date.
- Asking the customer to check a date that doesn't match their order.

## Growth

Now: brand on every table and lookup, no state in the web service, workers that
share the queue, and indexes on common lookups. Later, in the architecture
document: a partitioned broker, archiving, read copies and per-brand limits.
