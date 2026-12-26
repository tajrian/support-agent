#!/bin/bash
# On the server:  deploy TAG        put a release online
#                 deploy rollback   go back to the release before
# If the new release doesn't become healthy, the old one is put back by itself.
set -euo pipefail
cd /opt/support-agent
exec 9> deploy.lock
flock -n 9 || { echo "another deploy is running"; exit 1; }
source ./server.env

touch current previous
current=$(cat current)
tag=${1:?which release}
if [ "$tag" = rollback ]; then tag=$(cat previous); fi
if ! [[ "$tag" =~ ^[A-Za-z0-9._-]+$ ]]; then echo "no such release"; exit 1; fi

aws ecr get-login-password --region "$REGION" |
  docker login --username AWS --password-stdin "${IMAGE%%/*}" > login.log 2>&1

address=$(curl -sf -m 10 https://checkip.amazonaws.com)
export SITE="${address//./-}.sslip.io"

start() {
  export APP_IMAGE="$IMAGE:$1"
  docker pull -q "$APP_IMAGE" || return 1
  # The payment mock forgets its refunds when it restarts, so it keeps its first image.
  [ -s payments_image ] || echo "$APP_IMAGE" > payments_image
  PAYMENTS_IMAGE=$(cat payments_image)
  export PAYMENTS_IMAGE
  # These files come out of the image, so they always match its code.
  local file
  for file in docker-compose.yml deploy/live.yml deploy/Caddyfile; do
    docker run --rm "$APP_IMAGE" cat "$file" > "$(basename "$file")" || return 1
  done
  docker compose -p support-agent -f docker-compose.yml -f live.yml \
    up -d --no-build --remove-orphans --wait --wait-timeout 120
}

if start "$tag"; then
  if [ "$tag" != "$current" ]; then echo "$current" > previous; fi
  echo "$tag" > current
  echo "online: $tag at https://$SITE"
  exit 0
fi

echo "FAILED: $tag did not become healthy"
if [ -n "$current" ] && [ "$tag" != "$current" ] && start "$current"; then
  echo "put back: $current"
fi
exit 1
