# Team plan: two junior engineers, two weeks

**Goal:** the safe basics live for customers of all three brands, and proof that it solves their problem.

With AI, the code is the quick part. On an earlier robot (AMR) project I learned that the solution that
looked perfect on paper was not the most cost-effective. So only a quarter of our time goes to code.

## How we split the work

Three people for 10 days is 30 working days. Each part gets a quarter, 7.5 days.

| Part | What we do | Me | Junior A | Junior B |
|---|---|---|---|---|
| **1. Make it work** | Connect the real chat and live orders, deploy, fix problems | 5.5 | 2 | |
| **2. Security and correct data** | Try to break brand separation and refunds. Check orders and policies against the brand's own records | 3 | 3 | 1.5 |
| **3. The ground reality** | Sit with each brand's operations team. Can they use it? Does it save them work? Call customers | 1 | | 6.5 |
| **4. Testing, and how it is doing** | The tests below. Grafana: speed, crashes, traffic, cost. Find out why replies are wrong | 0.5 | 5 | 2 |

I keep the code for refunds, brand separation and keys. A mistake there loses money or leaks data.

## When

**Live on day 1, all three brands by day 7.** These are working days. We agree the exact dates with the
head of operations, who gets an update every day.

| Day | Step |
|---|---|
| **1** | The agent is live, connected to the real chat and orders |
| **2** | The support teams start using it. We attack it ourselves: other brands, fake admins, double refunds |
| **3 to 4** | A/B test with real customers of all three brands |
| **5 to 6** | Fix what the test shows. The support teams check 100 real conversations |
| **7** | Live for all customers of the three brands |

**Days 8 to 10: prove it.** Follow trends and cost, and write how to scale.

**Goals for day 7:** 95 in 100 replies correct, 8 in 10 customers say it helped, the operations team
says it saves work, and no double refund or data leak at all. A brand that misses them waits.

## How we test

- **Unit:** each rule alone. **Integration:** AI, database, payments, crashes and 50 messages at once.
- **Real life:** the operations teams use it. **A/B:** customers with the agent against customers without it: time, solved or not, cost.

**When a reply is wrong,** we find the cause first: **the prompt**, the order data, the policy, or the AI
model. Every wrong reply becomes a new test case, and a prompt change must pass the whole evaluation.
If the agent still doesn't help, we say so and change the solution.

## What we will not build

- **Scaling for huge traffic.** We measure first, so we fix the real limit and not a guess.
- **Photos, voice messages and other new features,** until customers or the operations teams ask.
- **Our own AI model.** Claude, with Gemini as the backup, is good enough and cheap.

## How I check their work

- **Every day, 15 minutes:** each shows one number or one real conversation, with the graph or log line
  behind it, and what comes next. I also re-check 10 reviewed replies a day.
- **Code and prompts:** small changes, reviewed the same day, whether a person or AI wrote them.
  Nothing goes live unless the tests, evaluation and crash tests pass.
