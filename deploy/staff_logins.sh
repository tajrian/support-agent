#!/bin/bash
# On the server:  staff-logins      makes new passwords for the two staff and shows them once
# The passwords are kept only in .env on the server. Old ones stop working.
set -euo pipefail
cd /opt/support-agent
umask 077
rina=$(openssl rand -hex 10)
karim=$(openssl rand -hex 10)
brands='["aurora", "bytekart", "greenleaf"]'
{
  grep -v '^STAFF_USERS=' .env
  echo "STAFF_USERS='[{\"name\": \"rina\", \"password\": \"$rina\", \"brands\": $brands}, {\"name\": \"karim\", \"password\": \"$karim\", \"brands\": $brands}]'"
} > .env.new
mv .env.new .env
deploy "$(cat current)" 2> restart.log
echo
echo "Save these now, they are not shown again:"
echo "  rina   $rina"
echo "  karim  $karim"
