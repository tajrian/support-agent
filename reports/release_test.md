# Release test

Done on 26 Dec 2026 on the live site.

| Test | What we did | Result |
|---|---|---|
| Automatic deploy | Pushed commit `c4e9f8e` to `main` | All checks passed and it went online by itself ([run](https://github.com/tajrian/support-agent/actions/runs/51914603826)) |
| Rollback | Pressed Rollback | `v1` was online again after 35 seconds ([run](https://github.com/tajrian/support-agent/actions/runs/51916656372)) |
| Return | Rolled to `c4e9f8e` by name | Online after 35 seconds ([run](https://github.com/tajrian/support-agent/actions/runs/51916739921)) |
| Broken version | Commit `555e54c` raised the approval limit from BDT 2,000 to 20,000 on purpose | 6 tests and 1 evaluation case failed, the deploy was skipped and the live site stayed on `c4e9f8e` ([run](https://github.com/tajrian/support-agent/actions/runs/51917037282)) |

The refunds in the database were the same before and after each rollback: 14 paid, 1 rejected
and 1 waiting.
