#!/usr/bin/env bash
# One-time setup for automatic deploys (.github/workflows/deploy-vm.yml). Run it once, on a
# computer that can already deploy by hand (az login done, ~/.ssh/autoscope_vm exists) and
# has the GitHub CLI signed in with admin rights on the repository (gh auth login):
#
#   bash scripts/setup_ci_deploy.sh
#
# It makes a key used only by CI, adds its public half to the VM's deploy login, pins the
# VM's host key, and stores the private key and settings in GitHub. No secret is printed or
# kept on disk afterwards. Re-running it replaces the CI key (rotation).
set -euo pipefail

RG="${RG:-autoscope-dev}"
VM="${VM:-autoscope-dev-vm}"
DEPLOY_USER="${DEPLOY_USER:-deploy}"
KEY="${KEY:-$HOME/.ssh/autoscope_vm}"
REPO="${REPO:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}"

fail() { printf '\nSTOP: %s\n' "$*" >&2; exit 1; }
for tool in az gh ssh ssh-keygen; do command -v "$tool" >/dev/null || fail "$tool is not installed"; done
az account show >/dev/null 2>&1 || fail "run 'az login' first"
gh auth status >/dev/null 2>&1 || fail "run 'gh auth login' first"
[[ -f "$KEY" ]] || fail "$KEY not found: run 'bash scripts/vm_deploy.sh' once first (it creates it)"

echo "Switching the VM on"
az vm start -g "$RG" -n "$VM" -o none
IP=$(az vm show -d -g "$RG" -n "$VM" --query publicIps -o tsv)
SSH=(ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=20 "$DEPLOY_USER@$IP")
for _ in $(seq 1 12); do "${SSH[@]}" true 2>/dev/null && break; sleep 5; done
"${SSH[@]}" true || fail "cannot SSH to $DEPLOY_USER@$IP"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
ssh-keygen -t ed25519 -N "" -C "autoscope-github-ci" -f "$work/ci_key" -q

echo "Authorising the CI key on the VM (replacing any older CI key)"
"${SSH[@]}" "mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys \
  && sed -i '/ autoscope-github-ci\$/d' ~/.ssh/authorized_keys \
  && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys" < "$work/ci_key.pub"

echo "Pinning the VM's host key (read over the trusted connection)"
hostkey="$(${SSH[@]} 'cat /etc/ssh/ssh_host_ed25519_key.pub' | awk '{print $1" "$2}')"
printf '%s %s\n' "$IP" "$hostkey" > "$work/known_hosts"

echo "Storing the settings in GitHub ($REPO, environment staging)"
gh api -X PUT "repos/$REPO/environments/staging" --silent
gh secret set VM_SSH_KEY --env staging --repo "$REPO" < "$work/ci_key"
gh secret set VM_KNOWN_HOSTS --env staging --repo "$REPO" < "$work/known_hosts"
gh variable set VM_HOST --env staging --repo "$REPO" --body "$IP"
gh variable set VM_DEPLOY_ENABLED --repo "$REPO" --body true

echo
echo "Checking that SSH is open for GitHub's runners (port 22)"
nsg_open=$(az network nsg list -g "$RG" --query "length(@[].securityRules[?destinationPortRange=='22' && access=='Allow' && (sourceAddressPrefix=='*' || sourceAddressPrefix=='Internet')][])" -o tsv 2>/dev/null || echo 0)
if [[ "${nsg_open:-0}" -gt 0 ]]; then
  echo "   ok: port 22 is open to the internet (key login only)"
else
  echo "   WARNING: port 22 does not look open to GitHub's runners. Allow inbound TCP 22 in the"
  echo "   VM's network security group, or deploys will time out at 'Reaching the VM'."
fi
echo
echo "Done. Merge deploy-vm.yml into develop: every push to develop now deploys to $IP."
