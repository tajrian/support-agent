# Order cleaning report

- Rows read: 185
- Orders loaded: 184
- Loaded, but the support team must handle any change or refund: 28
- Loaded, but the date could be read two ways: 31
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

## Rejected

| Line | Brand | Order | Reason |
|---|---|---|---|
| 182 | aurora | ORD-1010 | exact repeat of line 12 |

## Could not decide

### Orders with wrong or missing information

The AI agent won't cancel, change or refund these orders by itself. It passes the request to the brand's customer support team, who can check the real order first.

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

### Dates that can be read two ways

`07/12/2026` could mean 7 December or 12 July. We read the day first, because 26 other dates in the file only work that way, such as `15/12/2026`, and none only work month first. Only the client can say for sure.

| Line | Brand | Order | Reason |
|---|---|---|---|
| 3 | aurora | ORD-1001 | `07/12/2026` saved as 7 December 2026 |
| 4 | aurora | ORD-1002 | `07/12/2026` saved as 7 December 2026 |
| 14 | aurora | ORD-1012 | `05/12/2026` saved as 5 December 2026 |
| 17 | aurora | ORD-1015 | `05/12/2026` saved as 5 December 2026 |
| 25 | aurora | ORD-1023 | `09/12/2026` saved as 9 December 2026 |
| 30 | aurora | ORD-1028 | `09/12/2026` saved as 9 December 2026 |
| 32 | aurora | ORD-1030 | `07/12/2026` saved as 7 December 2026 |
| 39 | aurora | ORD-1037 | `07/12/2026` saved as 7 December 2026 |
| 59 | aurora | ORD-1057 | `03/12/2026` saved as 3 December 2026 |
| 63 | bytekart | ORD-1001 | `06/12/2026` saved as 6 December 2026 |
| 80 | bytekart | ORD-1018 | `08/12/2026` saved as 8 December 2026 |
| 93 | bytekart | ORD-1031 | `05/12/2026` saved as 5 December 2026 |
| 94 | bytekart | ORD-1032 | `11/12/2026` saved as 11 December 2026 |
| 95 | bytekart | ORD-1033 | `10/12/2026` saved as 10 December 2026 |
| 98 | bytekart | ORD-1036 | `07/12/2026` saved as 7 December 2026 |
| 101 | bytekart | ORD-1039 | `06/12/2026` saved as 6 December 2026 |
| 102 | bytekart | ORD-1040 | `09/12/2026` saved as 9 December 2026 |
| 106 | bytekart | ORD-1044 | `08/12/2026` saved as 8 December 2026 |
| 108 | bytekart | ORD-1046 | `02/12/2026` saved as 2 December 2026 |
| 120 | bytekart | ORD-1058 | `03/12/2026` saved as 3 December 2026 |
| 127 | greenleaf | ORD-1005 | `06/12/2026` saved as 6 December 2026 |
| 131 | greenleaf | ORD-1009 | `07/12/2026` saved as 7 December 2026 |
| 139 | greenleaf | ORD-1017 | `11/12/2026` saved as 11 December 2026 |
| 146 | greenleaf | ORD-1024 | `03/12/2026` saved as 3 December 2026 |
| 148 | greenleaf | ORD-1026 | `02/12/2026` saved as 2 December 2026 |
| 154 | greenleaf | ORD-1032 | `03/12/2026` saved as 3 December 2026 |
| 155 | greenleaf | ORD-1033 | `06/12/2026` saved as 6 December 2026 |
| 158 | greenleaf | ORD-1036 | `06/12/2026` saved as 6 December 2026 |
| 165 | greenleaf | ORD-1043 | `02/12/2026` saved as 2 December 2026 |
| 176 | greenleaf | ORD-1054 | `06/12/2026` saved as 6 December 2026 |
| 179 | greenleaf | ORD-1057 | `06/12/2026` saved as 6 December 2026 |
