#!/bin/bash
# On your computer:  bash deploy/live_load_test.sh URL LOGINS_FILE
# Runs the load test on the live site. LOGINS_FILE is the private file with the staff
# passwords; it is only read, and nothing from it is printed.
set -euo pipefail
cd "$(dirname "$0")/.."
STAFF_USERS=$(awk '$1 == "rina" || $1 == "karim" {
  printf "%s{\"name\":\"%s\",\"password\":\"%s\"}", (n++ ? "," : "["), $1, $2 } END { print "]" }' "$2")
export STAFF_USERS WEB_URL="$1" PAYMENTS_URL="" REPORT=load_test_live.md
"${PYTHON:-.venv/bin/python}" load_test.py
