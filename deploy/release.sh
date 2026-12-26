#!/bin/bash
# In GitHub:  release.sh RELEASE    asks the server to deploy it, and waits for the result
set -euo pipefail
id=$(aws ssm send-command --document-name support-agent-deploy --instance-ids "$SERVER" \
  --parameters "release=$1" --query Command.CommandId --output text)
for _ in $(seq 100); do
  sleep 5
  status=$(aws ssm get-command-invocation --command-id "$id" --instance-id "$SERVER" \
    --query Status --output text 2>/dev/null || echo Pending)
  case "$status" in Pending | InProgress | Delayed) ;; *) break ;; esac
done
aws ssm get-command-invocation --command-id "$id" --instance-id "$SERVER" \
  --query StandardOutputContent --output text | grep -E '^(online|FAILED|put back|no such|another)' || true
echo "result: $status"
[ "$status" = Success ]
curl -sf --retry 5 --retry-all-errors -m 10 "$SITE_URL/health"
