# Safe multi-brand support agent

[![CI](https://github.com/tajrian/support-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/tajrian/support-agent/actions/workflows/ci.yml)

A Forward Deployed Engineer project: a support agent for three brands, **planned to be live on day 1
and open to all their customers by day 7.**

It answers order messages for Aurora, ByteKart and GreenLeaf in Bangla, Banglish and English. It does
what it safely can and hands the rest to a person. **No order is ever refunded twice by this system.**

I built this first version from 23 to 27 December 2026. It runs on AWS and updates itself after every
change that passes the checks.

[Run it](#run-it) · [How I worked](#how-i-worked) · [Growing to 200 brands](#growing-to-200-brands) · [Design](DESIGN.md) · [7-day plan](docs/client_plan.md) · [Where the AI was wrong](AI_NOTES.md)

## What was tested

| Question | Result |
|---|---|
| Is anyone paid twice if the system is killed in the middle of a refund? | **0 of 120 refunds**, with workers killed again and again |
| Does the agent choose the right action, with real Claude? | [**34 of 34 cases**](reports/evaluation_claude.md), including attacks |
| Is it safe if the AI itself is fooled? | [**36 of 36 cases**](reports/evaluation.md), with an AI that does what the attacker wants |
| 50 messages at the same moment, with real Claude? | [All answered within **3.4 seconds**](reports/load_test_ai.md) |
| What does the AI cost? | About **$0.23 for 1,000 messages** |
| How fast can a bad release be undone? | [**35 seconds**](reports/release_test.md), tested on the live server |

Payments go to the client's test payment service, so no real money moves. The backup AI, Gemini, is
weaker: [24 of 34](reports/evaluation_gemini.md).

## How it works

```mermaid
flowchart LR
    C[Customer message] --> A[AI picks one action<br/>from a fixed list]
    A --> R{Our code checks<br/>owner, policy, limit}
    R -->|allowed| D[Do it]
    R -->|not allowed| N[Say no, and why]
    R -->|not sure, or above BDT 2,000| H[A person decides]
    D -->|if it is a refund| W[Worker pays once]
    H -->|approved| W
```

The AI understands the message, but it never decides about money. The same rules bind the AI and the staff.

![A refund waiting for a person, with the customer's own words, the order and the Approve button](docs/images/refund_approval.png)

## How I worked

The code is written with Claude Code. The decisions are mine, and I questioned its work at every step.
That is how I get the most out of AI: it does the fast work, and I decide what is right.

**What I had the AI do**

- **Review before building:** act as a strict senior engineer and look for double refunds, data leaks
  and crashes in each design
- **Build and test together:** 178 automatic tests, and crash tests that kill real workers
- **Attack its own work:** fake admins, other brands' orders, password guessing, very large messages
- **Prove it with real AIs:** the same cases on Claude and Gemini, with the time and cost measured

**What I changed**

| The AI suggested | I decided |
|---|---|
| Staff could approve a refund for an order that had already shipped | A person is an approval step, not a way around the rules. Code blocks it for everyone |
| A list of fixed words to understand customers | Real customers don't write like that. The AI reads the message, and code checks the action |
| Let the AI tell customers what happened to their money | It could say "refunded" when nothing was paid. Those replies are now fixed text, in the customer's language |
| Guess the date when a day and month could be swapped | I went through all 31 such orders myself, and then decided |
| Open to customers on day 5 | Live on day 1. The client gets something real, and an update, from the first day |
| Nothing about password guessing | I brought a list of common attacks and had each one tried. Two gaps were found and closed |

The full list, with the AI's mistakes, is in [AI_NOTES.md](AI_NOTES.md).

## Live in 7 working days

| Day | What happens |
|---|---|
| **1** | The agent is live, and the head of operations gets the first daily update |
| **2** | The support teams start using it, and we attack it ourselves |
| **3 to 4** | A/B test with real customers |
| **5 to 6** | The teams check 100 conversations, and we fix what was wrong |
| **7** | Live for all customers of the three brands |

An earlier robot project taught me that the solution that looks perfect on paper is not always the
right one. So only a quarter of the time goes to code. The rest is security, testing and sitting with
the people who use it: [working with the client's teams](docs/client_plan.md) and
[the team plan](docs/team_plan.md).

## Growing to 200 brands

This version runs on one server. The target is **200 brands and 1 million messages a day**. The rules
stay the same: the AI understands, our code decides, and a refund is saved before it is paid.

```mermaid
flowchart TB
    C[Customers of 200 brands] --> W[Web servers<br/>check the sender, save, answer at once]
    W --> Q[[Message queue<br/>in order for each customer]]
    Q --> M[10 to 20 message workers<br/>ownership, policy, limits]
    M <--> AI[Claude<br/>backup: Gemini]
    M --> S[Reply sender<br/>back to the customer]
    M -->|refund saved first| D[(Managed Postgres<br/>refuses another brand's rows<br/>standby copy, daily backups)]
    O[Order systems of the brands] -->|updated all the time| D
    P[Support teams] -->|approve or reject| D
    D --> R[Refund workers<br/>one fixed key per refund]
    R <--> Y[Payment provider]
    G[Monitoring and alerts] -.-> M
    G -.-> R

    classDef today fill:#dbeafe,stroke:#1d4ed8,color:#0f172a
    classDef grow fill:#dcfce7,stroke:#15803d,color:#0f172a
    class C,W,AI,P,R,Y today
    class Q,M,S,D,O,G grow
```

Blue exists today and gets more copies. Green is new or replaced when we grow.

| What could go wrong at that size | What will prevent it |
|---|---|
| One brand sees another brand's data | The database itself will refuse it, not only our code |
| A busy brand slows the others | Each brand gets its own message and AI limits |
| A slow AI delays refunds | Refunds have their own workers |
| A bad release reaches everyone | It will go to 5% of brands first, and return if errors rise |
| The cost grows too fast | Estimated at $11,700 a month, or $0.0004 per message. The limit is $0.005 |

The numbers, and the two choices I'm least sure about, are in [the architecture](docs/architecture.md).

## Run it

You need Docker with Compose. If you have the older command, type `docker-compose`.
Without an AI key, a keyword matcher answers simple questions, and cancel and address change stay off.
[What is not built yet](DESIGN.md#not-built-yet).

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
