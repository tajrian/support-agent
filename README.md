# Safe multi-brand support agent

Answers order messages for Aurora, ByteKart and GreenLeaf. It does what it safely can
and hands the rest to a person. No order is ever refunded twice by this system.

**Work in progress.** Not built yet: the connection to a real AI, policy versions, CI and the cloud deployment ([full list](DESIGN.md#not-built-yet)). Until the AI is connected, a keyword matcher
answers simple questions, and cancel and address change stay off.

## Run it

You need Docker with Compose. If you have the older command, type `docker-compose`.

1. `cp .env.example .env`, then replace `CHANGE-ME` with a password of 12 or more characters.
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
<http://127.0.0.1:8000/staff>, log in with the name and password from `.env`, and approve it.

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

## Known limits

- `/webhook` is open so that it can be tested easily. Anyone who can reach it can claim any
  phone number. In real use, set `WEBHOOK_SECRET` and let only the chat platform call it.
- If staff pay a refund outside the staff page, this system won't know about it.
- Order statuses are loaded once and not updated from the client's system. An order that was
  "shipped" in the export stays "shipped" here, so it can't be refunded even after it arrives.
- If a customer writes from a new phone, a person must take over. The staff page can't start
  a refund for them.

## More

- [DESIGN.md](DESIGN.md): the rules, refund states and why
- [reports/order_cleaning.md](reports/order_cleaning.md): what was fixed, rejected or left undecided
- [AI_NOTES.md](AI_NOTES.md): where the AI was wrong
