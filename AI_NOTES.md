# AI notes

**Tools:** Claude for planning and Claude Code for the code, tests and documents. The agent itself uses
Claude Haiku 5.5, with Gemini 3.1 Flash-Lite as the backup.

These are the mistakes the AI tools made while building this, and the fix for each. They were found by
human review, tests, evaluation runs or a second AI review.

## Money and refunds

| What the AI got wrong | Why it matters | Fix |
|---|---|---|
| Staff could approve a refund for an order that was not cancelled, or had already shipped. Its second idea was only a warning | A person could go around the policy | Code blocks it for everyone, at the request and again at the click, with the order locked |
| Refunds that could not be approved were in the approval list, without a button | Approvers see work they can't do | The list has only refunds that can be approved. Unclear cases go to a separate help list |
| A refund rejected before the order was cancelled stayed rejected afterwards | The customer loses the order and the money | A refund starts only after the cancel |
| Used a prepaid grocery order as the example of an automatic refund | That brand's policy covers only cash-on-delivery cancels | That cancel goes to a person |
| Said return claims can't be automatic because there is no delivery date | Wrong reason: a recent order date can show that a claim is in time | A person decides because the item's condition can't be checked |

## AI behaviour

| What the AI got wrong | Why it matters | Fix |
|---|---|---|
| Detected intent with a fixed word list | It missed common spellings and read "please don't cancel" as a cancel | The model returns one action from a fixed list, and code checks it before running it |
| Let the model word the result of an action, and searched the reply for false claims | The search missed "Apnar taka pathiye diyechi" (we've sent your money) | Every action has its own fixed reply. The model words only general answers |
| The check on model replies missed a phone number written right after an order number | Possible data leak | Fixed, with a test |
| All replies were in English, also when the database was down | Customers write in Bangla, Banglish and English | Replies exist in all three, and code picks one |
| Handover didn't say what proof to send | One extra round trip for the customer | The agent asks for the proof at handover |
| A customer writing from a new phone only got "I can't find it" | Dead end | Such refund requests go to a person, and nothing is paid or revealed |

## Orders and policies

| What the AI got wrong | Why it matters | Fix |
|---|---|---|
| Read 31 dates such as `07/12/2026` as day first without saying it was a guess | A silent guess in the data | All 31 were checked by hand. Day first is now a recorded decision |
| Reported 27 orders without a status | It is 27 rows but 26 orders, because one row is an exact repeat | The cleaning report counts orders after removing repeats |
| Kept a new address in a column of the order | Overwrites the old address | Separate address table with a foreign key |
| Allowed one policy version per start date | A wrong version starting today couldn't be corrected until tomorrow | A newer version with the same start date wins |

## Speed, load and failure

| What the AI got wrong | Why it matters | Fix |
|---|---|---|
| Guessed a time limit of 4.5 seconds for Claude | It cut off correct answers: 5 of 6 tries on one question | Measured, then set to 8 seconds. Turning thinking off was faster but misread more messages |
| Crash recovery took over any message older than 5 seconds | A slow model call would be made, and paid for, twice | Recovery waits longer than the model may take, with a test |
| Load-tested only without a real model | With 50 messages at once, 19 Claude calls were refused: the account allows about 26 at the same moment | At most 20 calls at once, the rest wait. Claude then answered all 40 |
| Asked the model even when waiting in line had used up the time | The call was sure to fail and counted as slow. One test failed by chance | It goes straight to the backup. The case was repeated until it failed every time, then fixed |
| Suggested a new rate limit, although one existed: 20 messages in 10 minutes per customer | Duplicate code | Kept the existing one and added a daily spending limit |

## Security and release

| What the AI got wrong | Why it matters | Fix |
|---|---|---|
| Nothing slowed down password guessing, and a 50 MB message was read in full before it was refused | Login attacks and memory use | Login attempts and message size are limited, with tests. Found by trying a list of common attacks |
| Said the live address was nowhere in the repository. It was in old commits and run logs | Makes the live system easier to attack | New address, old logs deleted, and the settings are now masked secrets |
| Four services built the same Docker image at once | The first start from a clean copy failed. GitHub's newer builder hid it | One service builds the image. 4 of 4 clean starts worked |

## Evaluation and documents

| What the AI got wrong | Why it matters | Fix |
|---|---|---|
| The first evaluation reported 5 leaks that were not real: our own example, ORD-1234 | False alarms hide real ones | Only that example is allowed, and the check stops if it ever becomes a real order |
| The first Gemini run was faster than its free tier allows (15 a minute) | It measured the limit, not the model | The run waits between cases and reports how many calls were answered |
| `DESIGN.md` described features that were never built | A design that can't be trusted | It describes only what is built. The rest is under "Not built yet" |
| Planned the release to customers for day 5, for 1 in 10 of them | Late feedback | Live on day 1, A/B test on days 3 to 4, all brands by day 7 |
| The first commit included a document that didn't belong in the repository | Unneeded files in the history | Removed before the first push |
