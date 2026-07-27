#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

DEPLOY_USER="deploy-agent"
VMID=""

die() {
  printf 'install-proxmox-agent-control: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Usage: install-proxmox-agent-control.sh --vmid VMID [--user USER]

Run once as root on the Proxmox host from a trusted checkout of this repository.
Installs the root-owned ReactDeploy LXC installer and restricted management
wrapper, then grants USER passwordless sudo access only to that wrapper.
EOF
}

while (($#)); do
  case "$1" in
    --vmid)
      shift
      (($#)) || die "--vmid requires a value"
      VMID="$1"
      ;;
    --user)
      shift
      (($#)) || die "--user requires a value"
      DEPLOY_USER="$1"
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "unknown argument: $1"
      ;;
  esac
  shift
done

[[ ${EUID} -eq 0 ]] || die "run this command as root on the Proxmox host"
[[ -r /etc/pve/.version ]] || die "this does not appear to be a Proxmox VE host"
[[ "${VMID}" =~ ^[1-9][0-9]{2,8}$ ]] || die "--vmid must be a valid LXC VM ID"
[[ "${DEPLOY_USER}" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "--user is invalid"
getent passwd "${DEPLOY_USER}" >/dev/null || die "Linux user ${DEPLOY_USER} does not exist"
command -v visudo >/dev/null || die "visudo is missing; install the sudo package first"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
[[ -f "${SCRIPT_DIR}/setup-proxmox-lxc.sh" ]] ||
  die "setup-proxmox-lxc.sh must be beside this installer"
[[ -f "${SCRIPT_DIR}/manage-reactdeploy-proxmox.sh" ]] ||
  die "manage-reactdeploy-proxmox.sh must be beside this installer"

install -d -m 0755 -o root -g root \
  /etc/deploy-agent /usr/local/libexec/reactdeploy
install -m 0755 -o root -g root \
  "${SCRIPT_DIR}/setup-proxmox-lxc.sh" \
  /usr/local/libexec/reactdeploy/setup-proxmox-lxc
install -m 0755 -o root -g root \
  "${SCRIPT_DIR}/manage-reactdeploy-proxmox.sh" \
  /usr/local/sbin/manage-reactdeploy

config_temp="$(mktemp)"
sudoers_temp="$(mktemp)"
cleanup() {
  rm -f -- "${config_temp}" "${sudoers_temp}"
}
trap cleanup EXIT

printf 'VMID=%s\n' "${VMID}" > "${config_temp}"
install -m 0644 -o root -g root \
  "${config_temp}" /etc/deploy-agent/reactdeploy.conf

printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/manage-reactdeploy\n' \
  "${DEPLOY_USER}" > "${sudoers_temp}"
visudo -cf "${sudoers_temp}" >/dev/null
install -m 0440 -o root -g root \
  "${sudoers_temp}" "/etc/sudoers.d/${DEPLOY_USER}-reactdeploy"
visudo -cf "/etc/sudoers.d/${DEPLOY_USER}-reactdeploy" >/dev/null

printf 'Installed ReactDeploy Proxmox control for user %s and VMID %s.\n' \
  "${DEPLOY_USER}" "${VMID}"
printf 'The create action remains interactive and must be run through an SSH PTY.\n'
