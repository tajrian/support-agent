# Architecture: from 3 brands to 200

**Today:** one server runs the web service, the refund worker and Postgres. It handled 50 messages at
once. **Target:** 200 brands and 1 million messages a day. That is 12 a second on average, and we plan
for 60 a second at busy times (my assumption: 5 times the average).

The rule that never changes: **the AI understands and writes, our code decides.**

```mermaid
flowchart LR
    C[Customer chat] --> W[Webhook<br/>checks sender, saves, answers at once]
    W --> Q[[Message queue<br/>in order per customer]]
    Q --> M[Message workers<br/>rules, limits, actions]
    M <--> A[Claude<br/>backup: Gemini]
    M <--> D[(Postgres<br/>every row has a brand)]
    M --> S[Reply sender] --> C
    M -->|refund saved first| R[Refund workers]
    P[Person approves] --> R
    R <--> D
    R <--> Y[Payment provider]
    O[Brand order systems] --> D
    W & M & R -.-> G[Monitoring and alerts]
```

## What changes, and when

| Part | Today | At 200 brands |
|---|---|---|
| Webhook | Replies in the same request | Saves, answers "received", and replies later through the chat |
| Queue | Tables in Postgres | A managed queue (SQS FIFO) for messages. Refunds stay in Postgres |
| Workers | One of each | About 10 to 20 message workers, more when the queue grows |
| Database | On the same server | Managed Postgres with a standby copy, daily backups, tables split by month |
| Orders | Loaded once from a file | Updated all the time from each brand's system |

## Data isolation

Today every query filters by brand and customer, and the AI only sees that customer's orders. At 200
brands one forgotten filter is too big a risk, so Postgres will also refuse rows of another brand
(row-level security). Each brand gets its own message and AI spending limits, so one busy brand can't slow the
others. A brand that needs it can have its own database.

## Queues and ordering

- Messages are queued **per brand and customer**. One customer's messages stay in order, and
  different customers don't wait for each other.
- The queue can deliver twice, so the unique message ID in our database still decides. If an
  earlier message is missing, we wait up to 3 seconds, as today.
- Refunds have their own workers. A slow AI can't delay a refund, and a slow payment provider can't
  delay replies. One saved refund per order and one fixed key stay the protection against paying twice.
- A message that keeps failing goes to a person, never in circles.

## Model choice and monthly cost

**Claude Haiku 5.5 first, Gemini 3.1 Flash-Lite as the backup.** Haiku passed all 34 real cases, and
usually answers in 1.2 seconds. Gemini alone passed 24, mostly because it was slow. A larger model
such as Claude Sonnet 5.6 would cost about $158,000 a month, over the limit of $0.005 per message.

| For 30 million messages a month | USD |
|---|---|
| Claude, if every message needs it (2,336 tokens in, 59 out, measured) | 7,900 |
| Gemini for 5% of messages (assumed) | 800 |
| Servers, database, queue, logs (my estimate, not a quote) | 3,000 |
| **Total** | **about 11,700, or $0.0004 per message** |

At busy times we need about 70 AI calls at once and 9 million tokens a minute. Our account refused
calls above about 26 at once, so today we send at most 20 and the rest wait. We must agree a higher
limit with Anthropic before we grow.

## Monitoring

| We watch | We wake someone when |
|---|---|
| Refunds against the provider's records | Any difference, or a refund stuck for 10 minutes |
| Age of the oldest waiting message | Over 1 minute |
| Replies: time, failures, how often the backup AI is used | Backup above 10% for 5 minutes |
| Per brand: messages passed to a person, AI cost | Twice the brand's normal level |

Every reply and refund stays traceable: who or what decided it, from which policy version, and when.

## Rollback

**Today:** a release goes live only if the tests, evaluation and crash tests pass. If it isn't healthy, the
last version comes back by itself, or with one button. **Later:** a release first goes to 5% of
brands for an hour, and returns if errors or handovers rise. Policies already have versions, and prompts get
them too. Database changes only add, so the old version still works after a rollback.

## The two choices I am least sure about

1. **One shared database for all 200 brands.** It is cheap and simple to run, but one mistake could
   show one brand's data to another. I would move to separate databases if a contract asks for it, or if one
   brand slows the others.
2. **One small AI model for every message.** It passed our tests, but 34 cases are few, and real
   Bangla and Banglish vary a lot. I would send hard messages to a larger model if people correct
   more than 5 in 100 replies.
