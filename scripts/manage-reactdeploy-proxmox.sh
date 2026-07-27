#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'
umask 027

readonly CONFIG_FILE="/etc/deploy-agent/reactdeploy.conf"
readonly SETUP_SCRIPT="/usr/local/libexec/reactdeploy/setup-proxmox-lxc"

die() {
  printf 'manage-reactdeploy: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Usage: manage-reactdeploy {create|status|check|update|health} [EXPECTED_VMID]

Runs only the allowlisted ReactDeploy operation against the configured LXC.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

[[ ${EUID} -eq 0 ]] || die "this command must run through sudo"
[[ -f "${CONFIG_FILE}" ]] || die "missing configuration: ${CONFIG_FILE}"
[[ "$(stat -c '%U:%G' "${CONFIG_FILE}")" == "root:root" ]] ||
  die "${CONFIG_FILE} must be owned by root"
[[ -z "$(find "${CONFIG_FILE}" -maxdepth 0 -perm /022 -print -quit)" ]] ||
  die "${CONFIG_FILE} must not be group- or world-writable"

# The installer creates this root-owned file with a single VMID assignment.
# shellcheck source=/dev/null
source "${CONFIG_FILE}"
[[ "${VMID:-}" =~ ^[1-9][0-9]{2,8}$ ]] || die "configured VMID is invalid"

action="${1:-}"
expected_vmid="${2:-}"
(($# <= 2)) || die "too many arguments"
if [[ -n "${expected_vmid}" && "${expected_vmid}" != "${VMID}" ]]; then
  die "requested VMID ${expected_vmid} does not match configured VMID ${VMID}"
fi

require_lxc() {
  /usr/sbin/pct status "${VMID}" >/dev/null 2>&1 ||
    die "LXC ${VMID} does not exist; run the create action first"
}

case "${action}" in
  create)
    if /usr/sbin/pct status "${VMID}" >/dev/null 2>&1; then
      die "LXC ${VMID} already exists"
    fi
    [[ -x "${SETUP_SCRIPT}" ]] || die "missing root-owned installer: ${SETUP_SCRIPT}"
    export REACTDEPLOY_LOCKED_VMID="${VMID}"
    exec "${SETUP_SCRIPT}"
    ;;
  status)
    require_lxc
    exec /usr/sbin/pct status "${VMID}"
    ;;
  check)
    require_lxc
    exec /usr/sbin/pct exec "${VMID}" -- /usr/local/sbin/update-reactdeploy --check
    ;;
  update)
    require_lxc
    exec /usr/sbin/pct exec "${VMID}" -- /usr/local/sbin/update-reactdeploy
    ;;
  health)
    require_lxc
    exec /usr/sbin/pct exec "${VMID}" -- \
      /usr/bin/curl -fsS http://127.0.0.1:8080/api/health
    ;;
  -h|--help)
    usage
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac
