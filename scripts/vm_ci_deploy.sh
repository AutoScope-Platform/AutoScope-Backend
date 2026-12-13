#!/usr/bin/env bash
# Deploys the checked-out commit to the staging VM from CI (GitHub Actions). It does what
# scripts/vm_deploy.sh does on every later run (upload, rebuild, restart, wait for health),
# but needs no Azure login: only SSH access for the VM's "deploy" user.
#
# Required environment:
#   VM_HOST   public IP or host name of the VM
#   SSH_KEY   path to the private key whose public half is in ~deploy/.ssh/authorized_keys
# Optional:
#   SITE      public host name the API answers on (default: <ip-with-dashes>.sslip.io)
#   DEPLOY_USER (default: deploy)   KNOWN_HOSTS (path to a pinned known_hosts file)
#
# If the new version does not become healthy, the previous code and image are put back.
# (Database migrations already applied are not undone: keep migrations backwards compatible.)
set -euo pipefail

: "${VM_HOST:?VM_HOST is not set}"
: "${SSH_KEY:?SSH_KEY is not set}"
DEPLOY_USER="${DEPLOY_USER:-deploy}"
SITE="${SITE:-${VM_HOST//./-}.sslip.io}"
APP_DIR=/opt/autoscope
SHA="$(git rev-parse --short HEAD)"

opts=(-i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=20 -o IdentitiesOnly=yes)
if [[ -n "${KNOWN_HOSTS:-}" ]]; then
  opts+=(-o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$KNOWN_HOSTS")
else
  echo "warning: no pinned host key (VM_KNOWN_HOSTS); trusting the host key on first use" >&2
  opts+=(-o StrictHostKeyChecking=accept-new)
fi
SSH=(ssh "${opts[@]}" "$DEPLOY_USER@$VM_HOST")

step() { printf '\n== %s\n' "$*"; }

step "Reaching the VM"
if ! "${SSH[@]}" true; then
  echo "Cannot reach $VM_HOST over SSH. The VM switches off at 11pm (West Africa time):" >&2
  echo "start it (portal, or: az vm start -g autoscope-dev -n autoscope-dev-vm) and re-run." >&2
  exit 1
fi

step "Uploading $SHA"
git archive --format=tar HEAD | "${SSH[@]}" "set -e
  rm -rf $APP_DIR/code.new && mkdir -p $APP_DIR/code.new
  tar -x -C $APP_DIR/code.new
  echo $SHA > $APP_DIR/code.new/DEPLOYED_VERSION
  rm -rf $APP_DIR/code.prev
  [ -d $APP_DIR/code ] && mv $APP_DIR/code $APP_DIR/code.prev
  mv $APP_DIR/code.new $APP_DIR/code
  ln -sf $APP_DIR/.env $APP_DIR/code/deploy/vm/.env"

step "Building and starting"
"${SSH[@]}" "cd $APP_DIR/code/deploy/vm && sg docker -c '
  docker tag autoscope-api:latest autoscope-api:previous 2>/dev/null || true
  docker compose up -d --build --remove-orphans 2>&1 | tail -15
  docker compose up -d --force-recreate --no-deps caddy 2>&1 | tail -1
  docker compose exec -T -u root api chown app:app /data/uploads </dev/null'"

step "Waiting for https://$SITE/health/ready"
code=000
for _ in $(seq 1 40); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "https://$SITE/health/ready" || true)
  [[ "$code" == 200 ]] && break
  sleep 6
done

if [[ "$code" == 200 ]]; then
  echo "Deployed $SHA: /health/ready answers 200"
  exit 0
fi

echo "STOP: /health/ready answered '$code'. Putting the previous version back." >&2
"${SSH[@]}" "cd $APP_DIR/code/deploy/vm && sg docker -c 'docker compose logs --tail 40 api'" || true
"${SSH[@]}" "set -e
  [ -d $APP_DIR/code.prev ] || { echo 'no previous version to restore'; exit 1; }
  rm -rf $APP_DIR/code.failed && mv $APP_DIR/code $APP_DIR/code.failed
  mv $APP_DIR/code.prev $APP_DIR/code
  cd $APP_DIR/code/deploy/vm
  sg docker -c 'docker tag autoscope-api:previous autoscope-api:latest && docker compose up -d --no-build --remove-orphans'" || true
exit 1
