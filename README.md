# Safe multi-brand support agent

Answers order messages for Aurora, ByteKart and GreenLeaf. It does what it safely can
and hands the rest to a person. No order is ever refunded twice by this system.

Claude reads the messages, with Gemini as the backup. Without an AI key, as in a fresh copy, a
keyword matcher answers simple questions, and cancel and address change stay off. [What is not built yet](DESIGN.md#not-built-yet).

## Run it

You need Docker with Compose. If you have the older command, type `docker-compose`.

1. `cp .env.example .env`, then replace each `CHANGE-ME` with a password of 12 or more characters.
   To use the AI, add `ANTHROPIC_API_KEY`, and `GEMINI_API_KEY` for the backup.
2. Start everything:

```bash
docker compose up -d --build --wait web worker
```

This starts Postgres, loads the 184 cleaned orders, and starts the web service, the refund
worker and the client's unmodified payment mock. If a port is taken, set `WEB_PORT`,
`DB_PORT` or `PAYMENTS_PORT` in `.env`.

## Try it

Send the first sample message:

```bash
head -1 fde-data-pack/events.jsonl | curl -s http://127.0.0.1:8000/webhook -H 'Content-Type: application/json' -d @-
```

It asks for a refund of BDT 6,800, so it waits for a person. Open
<http://127.0.0.1:8000/staff>, log in with the name and password you chose in step 1, and approve it.

To see how any reply was decided, open "Message history" there and click "Explanation".

See what the payment provider really paid:

```bash
curl -s http://127.0.0.1:9000/refunds
```

## Kill it in the middle of a refund

Approve a refund, then immediately run:

```bash
docker compose kill web worker db
```

```bash
docker compose up -d --wait web worker
```

The refund finishes, or appears on the staff page under "Check the payment records".
It is never sent again after an unclear answer. Don't restart `payments` when checking for
double payments: the mock keeps its list only in memory. Our system is safe if it does
restart, and unclear refunds then go to a person.

## Change a policy

Open <http://127.0.0.1:8000/staff/policies>, change the text and the rules, pick a start date
and save. It counts from that day, without a restart. Every webhook answer shows the
`policy_version` it used.

## Run the tests

They need the database above, and Python 3.15.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
.venv/bin/python -m unittest
```

## Run the evaluation

36 cases, including our own attacks. It needs the same database and takes about 15 seconds.
It uses a pretend AI, so it tests our code, not how well an AI understands customers.

```bash
.venv/bin/python -m evals.run
```

The result is in [reports/evaluation.md](reports/evaluation.md).

To test a real AI, set its key and add its name. This costs a few cents at most:

```bash
.venv/bin/python -m evals.run claude
```

## Run the load test

50 messages at once, 10 of them repeats, then two people clicking on every refund at once. It
uses up refunds, so give it a separate copy with its own data and ports. `.env` needs two
people in `STAFF_USERS`, as in `.env.example`.

```bash
WEB_PORT=8200 DB_PORT=5533 PAYMENTS_PORT=9200 docker compose -p loadtest up -d --build --wait web worker
```

```bash
(set -a; . ./.env; WEB_URL=http://127.0.0.1:8200 PAYMENTS_URL=http://127.0.0.1:9200 .venv/bin/python load_test.py)
```

```bash
docker compose -p loadtest down -v
```

The result is in [reports/load_test.md](reports/load_test.md). With the AI keys set, Claude read all
40 messages and everyone had a reply within 3.4 seconds:
[reports/load_test_ai.md](reports/load_test_ai.md).

## The live system

`infra/` creates one AWS server, with OpenTofu or Terraform. `plan` creates nothing.

```bash
cd infra && tofu init && tofu plan
```

A push to `main` goes online by itself if every check passes. To go back, open Actions, choose
Rollback and click Run workflow.

On the server, `deploy TAG` puts a release online and `deploy rollback` goes back to the one
before. A release that doesn't become healthy is replaced by the old one.

The load test on the live site is in [reports/load_test_live.md](reports/load_test_live.md).
A rollback and a blocked broken version are in [reports/release_test.md](reports/release_test.md).

## Known limits

- `/webhook` is open so that it can be tested easily. Anyone who can reach it can claim any
  phone number. In real use, set `WEBHOOK_SECRET` and let only the chat platform call it.
- If staff pay a refund outside the staff page, this system won't know about it.
- Order statuses are loaded once and not updated from the client's system. An order that was
  "shipped" in the export stays "shipped" here, so it can't be refunded even after it arrives.
- A policy version changes the text and the cancel and address rules. Some fixed replies mention
  brand details, such as the proof to send for a return. Changing those needs a code change.
- If a customer writes from a new phone, a person must take over. The staff page can't start
  a refund for them.

## More

- [DESIGN.md](DESIGN.md): the rules, refund states and why
- [reports/order_cleaning.md](reports/order_cleaning.md): what was fixed, rejected or left undecided
- [docs/code_review.md](docs/code_review.md): review of the refund pull request
- [docs/postmortem.md](docs/postmortem.md): the refunds that were paid twice on 18 December
- [docs/team_plan.md](docs/team_plan.md): two junior engineers, two weeks
- [docs/client_message.md](docs/client_message.md): answer to the head of operations
- [docs/client_plan.md](docs/client_plan.md): how we work with the client's support teams
- [docs/architecture.md](docs/architecture.md): how it grows to 200 brands and 1 million messages a day
- [AI_NOTES.md](AI_NOTES.md): where the AI was wrong
