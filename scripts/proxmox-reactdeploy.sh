#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'

die() {
  printf 'proxmox-reactdeploy: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Usage: scripts/proxmox-reactdeploy.sh {create|status|check|update|health}

Uses .env.proxmox to invoke the restricted manage-reactdeploy command on the
Proxmox host. The create action allocates a TTY for the interactive installer.
EOF
}

action="${1:-}"
(($# == 1)) || {
  usage >&2
  exit 2
}
case "${action}" in
  create|status|check|update|health) ;;
  -h|--help)
    usage
    exit 0
    ;;
  *)
    die "unsupported action: ${action}"
    ;;
esac

REPOSITORY_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${REACTDEPLOY_PROXMOX_ENV:-${REPOSITORY_ROOT}/.env.proxmox}"
[[ -f "${ENV_FILE}" ]] || die "missing environment file: ${ENV_FILE}"

set -a
# This local, ignored file is maintained by the workstation owner.
# shellcheck source=/dev/null
source "${ENV_FILE}"
set +a

[[ "${PROXMOX_HOST:-}" =~ ^[a-zA-Z0-9._:-]+$ ]] || die "PROXMOX_HOST is invalid"
[[ "${PROXMOX_SSH_PORT:-}" =~ ^[1-9][0-9]{0,4}$ ]] ||
  die "PROXMOX_SSH_PORT is invalid"
[[ "${PROXMOX_SSH_USER:-}" =~ ^[a-z_][a-z0-9_-]*$ ]] ||
  die "PROXMOX_SSH_USER is invalid"
[[ "${PROXMOX_LXC_VMID:-}" =~ ^[1-9][0-9]{2,8}$ ]] ||
  die "PROXMOX_LXC_VMID is invalid"
[[ -r "${PROXMOX_SSH_KEY:-}" ]] ||
  die "SSH private key is not readable: ${PROXMOX_SSH_KEY:-unset}"

ssh_args=(
  -o BatchMode=yes
  -o IdentitiesOnly=yes
  -o StrictHostKeyChecking=yes
  -p "${PROXMOX_SSH_PORT}"
  -i "${PROXMOX_SSH_KEY}"
)
destination="${PROXMOX_SSH_USER}@${PROXMOX_HOST}"
remote_command=(
  sudo -n /usr/local/sbin/manage-reactdeploy
  "${action}" "${PROXMOX_LXC_VMID}"
)

if [[ "${action}" == "create" ]]; then
  exec ssh -tt "${ssh_args[@]}" "${destination}" "${remote_command[@]}"
fi
exec ssh "${ssh_args[@]}" "${destination}" "${remote_command[@]}"
