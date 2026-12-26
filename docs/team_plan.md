# Team plan: two junior engineers, two weeks

**Goal:** the safe basics live for customers of all three brands, and proof that it solves their problem.

With AI, the code is the quick part. On an earlier robot (AMR) project I learned that the solution that
looked perfect on paper was not the most cost-effective. So only a quarter of our time goes to code.

## How we split the work

Three people for 10 days is 30 working days. Each part gets a quarter, 7.5 days.

| Part | What we do | Me | Junior A | Junior B |
|---|---|---|---|---|
| **1. Make it work** | Connect the real chat and live orders, deploy, fix problems | 5.5 | 2 | |
| **2. Security and correct data** | Try to break brand separation and refunds. Check that orders and policies match the brand's own records. Agree how customer data may be used | 3 | 3 | 1.5 |
| **3. The ground reality** | Sit with each brand's operations team. Can they use it? Does it save them work? Call customers | 1 | | 6.5 |
| **4. How the system is doing** | Grafana: speed, crashes, traffic, cost. Compare customers with and without the agent. Find out why replies are wrong | 0.5 | 5 | 2 |

I keep the code for refunds, brand separation and keys. A mistake there loses money or leaks data.

## When

| Days | Step |
|---|---|
| **1 to 3** | Finish and connect. Learn how the operations teams answer today |
| **4 to 5** | Small release: 1 in 10 customers of each brand. A person reads every reply |
| **6** | Review with the operations teams, brand by brand: open, or fix first |
| **7** | Open to everyone, for each brand that meets the goals |
| **8 to 10** | Follow the trends and the long-run cost, improve, and write how we should scale |

**Goals to open:** 95 in 100 replies correct, 8 in 10 customers say it helped, the operations team says
it saves work, and no double refund or data leak at all.

## When a reply is wrong

We find the cause before we change anything: **the prompt**, the order data, the brand's policy, or
the AI model. A prompt change must pass the whole evaluation first, because fixing one reply can break
another. Every wrong reply becomes a new test case. If the agent still doesn't help, we say so and
change the solution.

## What we will not build

- **Scaling for huge traffic.** We measure first, so we fix the real limit and not a guess.
- **Photos, voice messages and other new features,** until customers or the operations teams ask.
- **Our own AI model.** Claude, with Gemini as the backup, is good enough and cheap.

## How I check their work

- **Every day, 15 minutes:** each shows one number or one real conversation, and what comes next.
- **Evidence:** "the worker is slow" needs the graph or the log line that shows it.
- **Second look:** I re-check 10 of the reviewed replies a day, and join the first meetings.
- **Code and prompts:** small changes, reviewed the same day, whether a person or AI wrote them.
  Nothing goes live unless the tests, evaluation and crash tests pass.
