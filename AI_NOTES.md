# AI notes

AI tool used: Claude (chat for planning, Claude Code for work in the repo).

| Date | What the AI got wrong or missed | Correction |
|---|---|---|
| 23 Dec 2026 | The first commit in the solution repo included the company's assignment PDF. | I asked whether it belonged there; the commit was rewritten without it before any push. |
| 23 Dec 2026 | Said return claims can never be automatic because there is no delivery date. A recent order date can show a claim is inside the window. | I questioned the rule. The stronger reason for human review is that the item's condition can't be checked. |
| 23 Dec 2026 | Handover to a human did not say what the customer should send next, which would cost an extra round trip. | I asked for the agent to collect proof at the moment of handover. |
| 23 Dec 2026 | Reported 27 orders without a status. It is 27 rows but 26 orders, because one row is an exact repeat. | The cleaning report showed the right count. |
| 23 Dec 2026 | Used a prepaid GreenLeaf order as the example of an automatic refund. GreenLeaf's policy only covers cancelling cash-on-delivery orders. | Caught while building: that cancel goes to a human. Automatic refunds apply to ByteKart before shipping. |
| 25 Dec 2026 | A customer writing from a different phone was told "I can't find it" and left there, although our own rule says a handover must not be a dead end. | I asked what happens with a different phone. Such refund requests now go to a person, with nothing paid. |
| 25 Dec 2026 | Saved 31 dates such as `07/12/2026` as 7 December because the rest of the file looked day first. That was still a guess. | I said they cannot be decided. I then went through the list of all 31 and decided day first is right, so it is now my decision, not a silent guess. |
| 25 Dec 2026 | Every reply was fixed English text, even to Bangla and Banglish messages, although the assignment asks for the customer's language. | I asked for it to be fixed. Replies now exist in all three languages and code picks one. |
| 25 Dec 2026 | The first version of the check on AI replies missed a phone number written right after an order number. | Found when the AI reviewed its own check. Fixed, with a test for it. |
| 25 Dec 2026 | Read the customer's intent from a hard-coded word list. It missed common spellings and read "please don't cancel" as a cancel. The AI first suggested adding more words. | I said hard coding is the wrong idea. The AI now returns a reply and one action from a fixed list, and our code checks the action before running it. |
| 25 Dec 2026 | Suggested keeping the new address in a column on the order. | I asked for an address table with a foreign key, so old addresses are kept. |
| 25 Dec 2026 | Let the AI word the result of an action and searched its reply for false claims. The search missed "Apnar taka pathiye diyechi" (we've sent your money). | I kept asking how it knows a reply is wrong. Every action now has its own fixed reply in the customer's language; the AI words only general answers. |
| 25 Dec 2026 | Let staff approve a refund for an order that was not cancelled or had already shipped. The AI then suggested only a warning. | I said a person is only an approval step and can't go beyond the rules. Code now blocks it for everyone, at the request and at the click. |
| 25 Dec 2026 | Put refunds that could not be approved yet in the approval list, with the button missing. | I said only a refund that can be approved should reach the approver. The assistant first asks the customer to cancel, and unclear cases go to a separate help list. |
| 25 Dec 2026 | A refund rejected before the order was cancelled stayed rejected afterwards, so the customer lost both the order and the money. | Found when the AI reviewed point 4. A refund now starts only after the cancel, so this can no longer happen. |
| 25 Dec 2026 | `DESIGN.md` described things that were never built, such as follow-up messages every 6 hours, as if they existed. | I said the design must match the code. It now describes only what is built, and lists the rest under "Not built yet". |
| 25 Dec 2026 | With the database down, the customer got a technical error in English. | I asked for it in the customer's own language. |
| 25 Dec 2026 | The first run of the evaluation reported 5 leaks that were not real: our own example, ORD-1234. | Found by reading every failure. The check now allows only that example, and stops if it ever becomes a real order. |
| 25 Dec 2026 | The plan allowed only one policy version per start date. A wrong version starting today could then not be corrected until tomorrow. | Found by the AI while building. A newer version with the same start date now counts as a correction. |
