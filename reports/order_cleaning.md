# Order cleaning report

- Rows read: 185
- Orders loaded: 184
- Loaded but flagged, so changes go to a human: 28
- Rows rejected: 1

## Fixed

### Formatted: same value, written in one style

| Column | In the file | Saved as | Rows |
|---|---|---|---|
| Date | `D Mon YYYY` | `YYYY-MM-DD` | 46 |
| Date | `DD/MM/YYYY` | `YYYY-MM-DD` | 61 |
| Phone | `01XXX-XXXXXX` | `+8801XXXXXXXXX` | 48 |
| Phone | `01XXXXXXXXX` | `+8801XXXXXXXXX` | 51 |
| Phone | `8801XXXXXXXXX` | `+8801XXXXXXXXX` | 35 |

Why these styles:

- **Date:** `YYYY-MM-DD` is the international standard (ISO 8601) and can't be misread. The database stores it as a real date, so it can sort orders and count days. By default, Postgres would read `07/12/2026` as July 12.
- **Phone:** `+880...` is the international standard (E.164), and customer messages use it too. We find an order by matching the phone, so both must be written the same way.

Example: `07/12/2026` is saved as `2026-12-07`. Both mean 7 December 2026.

Why slash dates are read day first: 26 of them only work that way, such as `15/12/2026`, and none only work month first. Another 31 could be read either way, such as `07/12/2026`.

**Question for the client:** does `07/12/2026` in your file mean 7 December or 12 July? We read it as 7 December.

## Rejected

| Line | Brand | Order | Reason |
|---|---|---|---|
| 182 | aurora | ORD-1010 | exact repeat of line 12 |

## Could not decide

| Line | Brand | Order | Reason |
|---|---|---|---|
| 7 | aurora | ORD-1005 | total is not a positive number: -13600 |
| 12 | aurora | ORD-1010 | status missing or unknown: empty |
| 14 | aurora | ORD-1012 | status missing or unknown: empty |
| 25 | aurora | ORD-1023 | status missing or unknown: empty |
| 34 | aurora | ORD-1032 | status missing or unknown: empty |
| 36 | aurora | ORD-1034 | status missing or unknown: empty |
| 47 | aurora | ORD-1045 | status missing or unknown: empty |
| 48 | aurora | ORD-1046 | status missing or unknown: empty |
| 50 | aurora | ORD-1048 | status missing or unknown: empty |
| 58 | aurora | ORD-1056 | status missing or unknown: empty |
| 72 | bytekart | ORD-1010 | impossible or unreadable date: 31/11/2026 |
| 76 | bytekart | ORD-1014 | status missing or unknown: empty |
| 77 | bytekart | ORD-1015 | status missing or unknown: empty |
| 82 | bytekart | ORD-1020 | status missing or unknown: empty |
| 83 | bytekart | ORD-1021 | status missing or unknown: empty |
| 94 | bytekart | ORD-1032 | status missing or unknown: empty |
| 96 | bytekart | ORD-1034 | status missing or unknown: empty |
| 98 | bytekart | ORD-1036 | status missing or unknown: empty |
| 109 | bytekart | ORD-1047 | status missing or unknown: empty |
| 111 | bytekart | ORD-1049 | status missing or unknown: empty |
| 130 | greenleaf | ORD-1008 | status missing or unknown: empty |
| 137 | greenleaf | ORD-1015 | status missing or unknown: empty |
| 138 | greenleaf | ORD-1016 | status missing or unknown: empty |
| 152 | greenleaf | ORD-1030 | status missing or unknown: empty |
| 162 | greenleaf | ORD-1040 | status missing or unknown: empty |
| 164 | greenleaf | ORD-1042 | status missing or unknown: empty |
| 166 | greenleaf | ORD-1044 | status missing or unknown: empty |
| 174 | greenleaf | ORD-1052 | status missing or unknown: empty |
