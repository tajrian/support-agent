# Order cleaning report

- Rows read: 185
- Orders loaded into the database: 184
- Of those, orders with a missing or illogical value: 28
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

- **Date:** `YYYY-MM-DD` is the international standard (ISO 8601) and can't be misread. The database stores it as a real date, so it can sort orders and count days.
- **Phone:** `+880...` is the international standard (E.164), and customer messages use it too. We find an order by matching the phone, so both must be written the same way.

## Rejected

| Line | Brand | Order | Reason |
|---|---|---|---|
| 182 | aurora | ORD-1010 | exact repeat of line 12 |

## Missing or illogical values we did not load (could not decide)

These orders are loaded, except for one value that is missing or makes no sense, such as a negative total. We didn't load or guess that value, so only that column is empty in the database. The order is marked.

The agent never guesses a missing value. For these orders, every cancel, address change and refund goes to a person. If the status is missing, a person also answers questions about it.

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
