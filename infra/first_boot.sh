#!/bin/bash
# Runs once, when the server is created: installs Docker and the deploy command.
# Terraform fills in the four dollar-brace names.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq docker.io docker-compose-v2
snap install aws-cli --classic

umask 077
mkdir -p /opt/support-agent
cd /opt/support-agent
cat > server.env <<'SETTINGS'
REGION=${region}
IMAGE=${image}
SETTINGS

# Made here, so the password is never in Terraform's files or in Git. The staff-logins
# command adds the staff passwords.
echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)" > .env

cat > /usr/local/bin/deploy <<'DEPLOY'
${deploy}
DEPLOY
cat > /usr/local/bin/staff-logins <<'STAFF'
${staff}
STAFF
chmod 700 /usr/local/bin/deploy /usr/local/bin/staff-logins
