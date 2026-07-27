#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

readonly REPOSITORY_DEFAULT="https://github.com/xDecisionSystems/reactDeploy.git"
readonly BRANCH_DEFAULT="main"
readonly API_BASE="https://api.cloudflare.com/client/v4"

STAGE="preflight"
CREATED_LXC=false
CREATED_TUNNEL_ID=""
TEMP_DIR=""
CF_CURL_CONFIG=""

log() { printf '\n\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mWARNING:\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

on_exit() {
  result=$?
  if [[ -n "${TEMP_DIR}" && -d "${TEMP_DIR}" ]]; then
    rm -rf -- "${TEMP_DIR}"
  fi
  unset ADMIN_PASSWORD CF_API_TOKEN DB_PASSWORD APP_SECRET TUNNEL_TOKEN
  if ((result != 0)); then
    printf '\nInstallation stopped during stage: %s\n' "${STAGE}" >&2
    if [[ "${CREATED_LXC}" == true ]]; then
      printf 'The LXC was preserved for diagnosis: pct status %s\n' "${VMID:-unknown}" >&2
    fi
    if [[ -n "${CREATED_TUNNEL_ID}" ]]; then
      printf 'Cloudflare tunnel %s may require review or removal.\n' "${CREATED_TUNNEL_ID}" >&2
    fi
  fi
}
trap on_exit EXIT

prompt() {
  local label="$1" default="${2:-}" value
  if [[ -n "${default}" ]]; then
    read -r -p "${label} [${default}]: " value </dev/tty
    printf '%s' "${value:-${default}}"
  else
    read -r -p "${label}: " value </dev/tty
    printf '%s' "${value}"
  fi
}

prompt_secret() {
  local label="$1" value
  read -r -s -p "${label}: " value </dev/tty
  printf '\n' >/dev/tty
  printf '%s' "${value}"
}

confirm() {
  local label="$1" default="${2:-no}" answer
  read -r -p "${label} [$([[ "${default}" == yes ]] && printf 'Y/n' || printf 'y/N')]: " answer </dev/tty
  answer="${answer:-${default}}"
  [[ "${answer,,}" =~ ^y(es)?$ ]]
}

choose_default() {
  local values="$1" fallback="$2"
  local first
  first="$(printf '%s\n' "${values}" | awk 'NF {print; exit}')"
  printf '%s' "${first:-${fallback}}"
}

cf_api() {
  local method="$1" path="$2" payload="${3:-}"
  local args=(--silent --show-error --fail-with-body --request "${method}"
    --config "${CF_CURL_CONFIG}" "${API_BASE}${path}")
  if [[ -n "${payload}" ]]; then
    args+=(--header "Content-Type: application/json" --data-binary @-)
    printf '%s' "${payload}" | curl "${args[@]}"
  else
    curl "${args[@]}"
  fi
}

[[ ${EUID} -eq 0 ]] || die "Run this installer as root on the Proxmox host"
for command in pct pvesh pvesm pveam curl jq openssl; do
  command -v "${command}" >/dev/null || die "Required command is missing: ${command}"
done
[[ -r /etc/pve/.version ]] || die "This does not appear to be a Proxmox VE host"

TEMP_DIR="$(mktemp -d /tmp/reactdeploy-setup.XXXXXX)"
LOCAL_NODE="$(hostname -s)"
NEXT_VMID="$(pvesh get /cluster/nextid --output-format json | tr -d '"')"
TEMPLATE_STORAGES="$(pvesm status -content vztmpl 2>/dev/null | awk 'NR>1 && $3=="active" {print $1}')"
ROOT_STORAGES="$(pvesm status -content rootdir 2>/dev/null | awk 'NR>1 && $3=="active" {print $1}')"
BRIDGES="$(ip -o link show type bridge 2>/dev/null | awk -F': ' '{print $2}' | cut -d@ -f1)"

printf '\nReactDeploy Proxmox LXC installer\n'
printf 'This creates an unprivileged Debian 13 container and Cloudflare Tunnel.\n\n'
printf 'Detected node: %s\nTemplate storage: %s\nRoot storage: %s\nBridges: %s\n' \
  "${LOCAL_NODE}" "${TEMPLATE_STORAGES//$'\n'/, }" "${ROOT_STORAGES//$'\n'/, }" \
  "${BRIDGES//$'\n'/, }"

STAGE="collecting Proxmox settings"
TARGET_NODE="$(prompt "Proxmox target node" "${LOCAL_NODE}")"
[[ "${TARGET_NODE}" == "${LOCAL_NODE}" ]] ||
  die "Run the installer on target node ${TARGET_NODE}; remote-node provisioning is not implicit"
if [[ -n "${REACTDEPLOY_LOCKED_VMID:-}" ]]; then
  [[ "${REACTDEPLOY_LOCKED_VMID}" =~ ^[1-9][0-9]{2,8}$ ]] ||
    die "REACTDEPLOY_LOCKED_VMID must be a valid LXC VM ID"
  VMID="${REACTDEPLOY_LOCKED_VMID}"
  printf 'LXC VM ID: %s (locked by the Proxmox control wrapper)\n' "${VMID}"
else
  VMID_DEFAULT="${REACTDEPLOY_DEFAULT_VMID:-${NEXT_VMID}}"
  [[ "${VMID_DEFAULT}" =~ ^[1-9][0-9]{2,8}$ ]] ||
    die "REACTDEPLOY_DEFAULT_VMID must be a valid LXC VM ID"
  VMID="$(prompt "LXC VM ID" "${VMID_DEFAULT}")"
fi
[[ "${VMID}" =~ ^[1-9][0-9]{2,8}$ ]] || die "Invalid VM ID"
! pct status "${VMID}" >/dev/null 2>&1 || die "VM ID ${VMID} already exists"
LXC_HOSTNAME="$(prompt "LXC hostname" "reactdeploy")"
[[ "${LXC_HOSTNAME}" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]] || die "Invalid LXC hostname"

TEMPLATE_STORAGE_DEFAULT="$(choose_default "${TEMPLATE_STORAGES}" "local")"
ROOT_STORAGE_DEFAULT="$(choose_default "${ROOT_STORAGES}" "local-lvm")"
BRIDGE_DEFAULT="$(choose_default "${BRIDGES}" "vmbr0")"
TEMPLATE_STORAGE="$(prompt "Container-template storage" "${TEMPLATE_STORAGE_DEFAULT}")"
ROOT_STORAGE="$(prompt "Root-disk storage" "${ROOT_STORAGE_DEFAULT}")"
DISK_GB="$(prompt "Root-disk size in GB" "32")"
CORES="$(prompt "CPU cores" "2")"
MEMORY_MB="$(prompt "Memory in MB" "4096")"
SWAP_MB="$(prompt "Swap in MB" "1024")"
for integer in "${DISK_GB}" "${CORES}" "${MEMORY_MB}" "${SWAP_MB}"; do
  [[ "${integer}" =~ ^[0-9]+$ ]] || die "Resource values must be integers"
done

USE_DATA_MOUNT=false
DATA_STORAGE=""
DATA_GB=""
if confirm "Create a dedicated /var/lib/reactdeploy data volume?" yes; then
  USE_DATA_MOUNT=true
  DATA_STORAGE="$(prompt "Application-data storage" "${ROOT_STORAGE}")"
  DATA_GB="$(prompt "Application-data volume size in GB" "64")"
  [[ "${DATA_GB}" =~ ^[1-9][0-9]*$ ]] || die "Invalid data-volume size"
fi

BRIDGE="$(prompt "Network bridge" "${BRIDGE_DEFAULT}")"
printf '%s\n' "${BRIDGES}" | grep -Fxq "${BRIDGE}" || die "Bridge ${BRIDGE} was not detected"
VLAN_TAG="$(prompt "VLAN tag (blank for none)" "")"
[[ -z "${VLAN_TAG}" || "${VLAN_TAG}" =~ ^[0-9]{1,4}$ ]] || die "Invalid VLAN tag"
FIREWALL=1
confirm "Enable the Proxmox firewall for this LXC?" yes || FIREWALL=0
IP_MODE="$(prompt "Network mode (dhcp/static)" "dhcp")"
[[ "${IP_MODE}" == "dhcp" || "${IP_MODE}" == "static" ]] || die "Network mode must be dhcp or static"
IP_CONFIG="dhcp"
GATEWAY=""
NAMESERVER=""
SEARCHDOMAIN=""
if [[ "${IP_MODE}" == "static" ]]; then
  IP_CONFIG="$(prompt "IPv4 address with CIDR (example 192.0.2.20/24)")"
  GATEWAY="$(prompt "IPv4 gateway")"
  [[ "${IP_CONFIG}" =~ ^[0-9.]+/[0-9]{1,2}$ ]] || die "Static address must include CIDR"
fi
NAMESERVER="$(prompt "DNS server (blank for Proxmox default)" "")"
SEARCHDOMAIN="$(prompt "DNS search domain (blank for none)" "")"
ONBOOT=1
confirm "Start the LXC automatically with the Proxmox node?" yes || ONBOOT=0
STARTUP=""
if ((ONBOOT)); then
  START_ORDER="$(prompt "Startup order" "30")"
  START_DELAY="$(prompt "Startup delay in seconds" "10")"
  STARTUP="order=${START_ORDER},up=${START_DELAY}"
fi
POOL="$(prompt "Proxmox resource pool (blank for none)" "")"
TAGS="$(prompt "Proxmox tags (blank for none)" "reactdeploy")"
DESCRIPTION="$(prompt "LXC description" "ReactDeploy preview platform")"

STAGE="collecting application settings"
REPOSITORY="$(prompt "GitHub repository URL" "${REPOSITORY_DEFAULT}")"
[[ "${REPOSITORY}" =~ ^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(\.git)?$ ]] ||
  die "Repository must be a credential-free GitHub HTTPS URL"
BRANCH="$(prompt "Platform update branch" "${BRANCH_DEFAULT}")"
[[ "${BRANCH}" =~ ^[A-Za-z0-9._/-]+$ ]] || die "Invalid Git branch"
ADMIN_USERNAME="$(prompt "Initial administrator username")"
[[ "${ADMIN_USERNAME}" =~ ^[A-Za-z0-9_.@+-]{3,120}$ ]] || die "Invalid administrator username"
ADMIN_USERNAME="${ADMIN_USERNAME,,}"
ADMIN_PASSWORD="$(prompt_secret "Initial administrator password (minimum 12 characters)")"
ADMIN_CONFIRM="$(prompt_secret "Confirm administrator password")"
[[ "${ADMIN_PASSWORD}" == "${ADMIN_CONFIRM}" ]] || die "Administrator passwords do not match"
((${#ADMIN_PASSWORD} >= 12)) || die "Administrator password must be at least 12 characters"
unset ADMIN_CONFIRM

STAGE="collecting Cloudflare settings"
PUBLIC_URL="$(prompt "Complete public deployment URL" "https://reactdeploy.example.com")"
PUBLIC_URL="${PUBLIC_URL%/}"
[[ "${PUBLIC_URL}" =~ ^https://([A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9])$ ]] ||
  die "Deployment URL must be an HTTPS origin with no path, query, or fragment"
PUBLIC_HOSTNAME="${BASH_REMATCH[1],,}"
CF_ACCOUNT_ID="$(prompt "Cloudflare account ID")"
CF_ZONE_ID="$(prompt "Cloudflare zone ID")"
[[ "${CF_ACCOUNT_ID}" =~ ^[A-Fa-f0-9]{32}$ ]] || die "Cloudflare account ID must be 32 hex characters"
[[ "${CF_ZONE_ID}" =~ ^[A-Fa-f0-9]{32}$ ]] || die "Cloudflare zone ID must be 32 hex characters"
CF_API_TOKEN="$(prompt_secret "Scoped Cloudflare API token")"
[[ -n "${CF_API_TOKEN}" ]] || die "Cloudflare API token is required"
TUNNEL_NAME="$(prompt "Cloudflare tunnel name" "reactdeploy-${VMID}")"
[[ "${TUNNEL_NAME}" =~ ^[A-Za-z0-9_.-]+$ ]] || die "Invalid tunnel name"

CF_CURL_CONFIG="${TEMP_DIR}/cloudflare-curl.conf"
printf 'header = "Authorization: Bearer %s"\n' "${CF_API_TOKEN}" > "${CF_CURL_CONFIG}"
chmod 0600 "${CF_CURL_CONFIG}"

log "Validating Cloudflare account, zone, token, and hostname"
cf_api GET "/accounts/${CF_ACCOUNT_ID}/cfd_tunnel?is_deleted=false" >/dev/null ||
  die "Token cannot read tunnels for the selected account"
existing_dns="$(cf_api GET "/zones/${CF_ZONE_ID}/dns_records?name=${PUBLIC_HOSTNAME}")" ||
  die "Token cannot read DNS records for the selected zone"
EXISTING_DNS_ID="$(jq -r '.result[0].id // empty' <<<"${existing_dns}")"
if [[ -n "${EXISTING_DNS_ID}" ]]; then
  warn "A DNS record already exists for ${PUBLIC_HOSTNAME}"
  confirm "Replace that DNS record during installation?" || die "Choose an unused deployment URL"
fi

printf '\nInstallation summary\n'
printf '  Proxmox: node=%s vmid=%s host=%s\n' "${TARGET_NODE}" "${VMID}" "${LXC_HOSTNAME}"
printf '  Compute: %s cores, %s MB RAM, %s MB swap\n' "${CORES}" "${MEMORY_MB}" "${SWAP_MB}"
printf '  Storage: root=%s:%sGB data=%s\n' "${ROOT_STORAGE}" "${DISK_GB}" \
  "$([[ "${USE_DATA_MOUNT}" == true ]] && printf '%s:%sGB' "${DATA_STORAGE}" "${DATA_GB}" || printf 'root disk')"
printf '  Network: bridge=%s vlan=%s ip=%s firewall=%s\n' "${BRIDGE}" "${VLAN_TAG:-none}" "${IP_CONFIG}" "${FIREWALL}"
printf '  GitHub: %s branch=%s\n' "${REPOSITORY}" "${BRANCH}"
printf '  Public URL: %s\n  Tunnel: %s\n' "${PUBLIC_URL}" "${TUNNEL_NAME}"
confirm "Create these Proxmox and Cloudflare resources?" || die "Installation cancelled"

STAGE="downloading Debian 13 template"
log "Locating Debian 13 LXC template"
pveam update >/dev/null
TEMPLATE_NAME="$(pveam available --section system | awk '$2 ~ /^debian-13-standard_/ {print $2; exit}')"
[[ -n "${TEMPLATE_NAME}" ]] || die "No Debian 13 standard template is available"
if ! pveam list "${TEMPLATE_STORAGE}" | awk '{print $1}' | grep -Fq "/${TEMPLATE_NAME}"; then
  pveam download "${TEMPLATE_STORAGE}" "${TEMPLATE_NAME}"
fi
TEMPLATE_REF="${TEMPLATE_STORAGE}:vztmpl/${TEMPLATE_NAME}"

STAGE="creating LXC"
log "Creating unprivileged LXC ${VMID}"
NET0="name=eth0,bridge=${BRIDGE},ip=${IP_CONFIG},firewall=${FIREWALL}"
[[ -n "${VLAN_TAG}" ]] && NET0+=",tag=${VLAN_TAG}"
[[ -n "${GATEWAY}" ]] && NET0+=",gw=${GATEWAY}"
CREATE_ARGS=(
  "${VMID}" "${TEMPLATE_REF}"
  --hostname "${LXC_HOSTNAME}"
  --unprivileged 1
  --cores "${CORES}"
  --memory "${MEMORY_MB}"
  --swap "${SWAP_MB}"
  --rootfs "${ROOT_STORAGE}:${DISK_GB}"
  --net0 "${NET0}"
  --onboot "${ONBOOT}"
  --description "${DESCRIPTION}"
)
[[ -n "${NAMESERVER}" ]] && CREATE_ARGS+=(--nameserver "${NAMESERVER}")
[[ -n "${SEARCHDOMAIN}" ]] && CREATE_ARGS+=(--searchdomain "${SEARCHDOMAIN}")
[[ -n "${STARTUP}" ]] && CREATE_ARGS+=(--startup "${STARTUP}")
[[ -n "${POOL}" ]] && CREATE_ARGS+=(--pool "${POOL}")
[[ -n "${TAGS}" ]] && CREATE_ARGS+=(--tags "${TAGS}")
pct create "${CREATE_ARGS[@]}"
CREATED_LXC=true
if [[ "${USE_DATA_MOUNT}" == true ]]; then
  pct set "${VMID}" --mp0 "${DATA_STORAGE}:${DATA_GB},mp=/var/lib/reactdeploy,backup=1"
fi
pct start "${VMID}"

STAGE="waiting for LXC networking"
log "Waiting for LXC networking"
network_ready=false
for _ in {1..60}; do
  if pct exec "${VMID}" -- bash -lc 'getent hosts deb.debian.org >/dev/null 2>&1'; then
    network_ready=true
    break
  fi
  sleep 2
done
[[ "${network_ready}" == true ]] || die "LXC did not obtain working DNS/network access"

STAGE="installing operating-system packages"
log "Installing PostgreSQL, Nginx, Node.js, Python, Git, and cloudflared"
pct exec "${VMID}" -- bash -lc \
  'apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl git jq nginx nodejs npm postgresql python3 python3-venv python3-pip openssl'
pct exec "${VMID}" -- bash -lc \
  'install -d -m 0755 /usr/share/keyrings && curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg > /usr/share/keyrings/cloudflare-main.gpg && echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" > /etc/apt/sources.list.d/cloudflared.list && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y cloudflared'

STAGE="configuring service accounts and database"
log "Creating service accounts and persistent directories"
pct exec "${VMID}" -- bash -lc \
  'id reactdeploy >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/reactdeploy --shell /usr/sbin/nologin reactdeploy; id cloudflared >/dev/null 2>&1 || useradd --system --home-dir /var/lib/cloudflared --shell /usr/sbin/nologin cloudflared; install -d -m 0750 -o reactdeploy -g reactdeploy /opt/reactdeploy/releases /var/lib/reactdeploy /var/lib/reactdeploy/backups/platform-updates /var/log/reactdeploy; install -d -m 0750 -o root -g reactdeploy /etc/reactdeploy; install -d -m 0750 -o root -g cloudflared /etc/reactdeploy/secrets'

DB_PASSWORD="$(openssl rand -hex 24)"
APP_SECRET="$(openssl rand -base64 48 | tr -d '\n')"
printf "CREATE USER reactdeploy WITH PASSWORD '%s';\nCREATE DATABASE reactdeploy OWNER reactdeploy;\n" \
  "${DB_PASSWORD}" | pct exec "${VMID}" -- runuser -u postgres -- psql -v ON_ERROR_STOP=1

cat > "${TEMP_DIR}/reactdeploy.env" <<EOF
REACTDEPLOY_DATABASE_URL=postgresql+psycopg://reactdeploy:${DB_PASSWORD}@127.0.0.1/reactdeploy
REACTDEPLOY_SECRET_KEY=${APP_SECRET}
REACTDEPLOY_EXTERNAL_URL=${PUBLIC_URL}
REACTDEPLOY_DATA_DIR=/var/lib/reactdeploy
REACTDEPLOY_FRONTEND_DIR=/opt/reactdeploy/current/frontend/dist
REACTDEPLOY_COOKIE_SECURE=true
REACTDEPLOY_MAX_UPLOAD_BYTES=524288000
REACTDEPLOY_DEFAULT_PROJECT_QUOTA_BYTES=524288000
REACTDEPLOY_BUILD_TIMEOUT_SECONDS=900
EOF
cat > "${TEMP_DIR}/update.conf" <<EOF
REPOSITORY="${REPOSITORY}"
BRANCH="${BRANCH}"
RETAIN_RELEASES=3
EOF
pct push "${VMID}" "${TEMP_DIR}/reactdeploy.env" /etc/reactdeploy/reactdeploy.env \
  --perms 0640 --user 0 --group 0
pct push "${VMID}" "${TEMP_DIR}/update.conf" /etc/reactdeploy/update.conf \
  --perms 0640 --user 0 --group 0

STAGE="installing ReactDeploy release"
log "Installing the current ReactDeploy release from GitHub"
REPOSITORY_PATH="${REPOSITORY#https://github.com/}"
REPOSITORY_PATH="${REPOSITORY_PATH%.git}"
curl -fsSL "https://raw.githubusercontent.com/${REPOSITORY_PATH}/${BRANCH}/scripts/update-reactdeploy.sh" \
  -o "${TEMP_DIR}/update-reactdeploy"
chmod 0755 "${TEMP_DIR}/update-reactdeploy"
pct push "${VMID}" "${TEMP_DIR}/update-reactdeploy" /usr/local/sbin/update-reactdeploy \
  --perms 0750 --user 0 --group 0
pct exec "${VMID}" -- /usr/local/sbin/update-reactdeploy
pct exec "${VMID}" -- test -x /usr/local/sbin/redeploy-reactdeploy

STAGE="installing system services"
log "Installing systemd and Nginx configuration"
for unit in reactdeploy-api.service reactdeploy-worker.service; do
  pct exec "${VMID}" -- cp "/opt/reactdeploy/current/deploy/systemd/${unit}" "/etc/systemd/system/${unit}"
done
pct exec "${VMID}" -- cp /opt/reactdeploy/current/deploy/nginx/reactdeploy.conf \
  /etc/nginx/sites-available/reactdeploy
pct exec "${VMID}" -- bash -lc \
  'ln -sfn /etc/nginx/sites-available/reactdeploy /etc/nginx/sites-enabled/reactdeploy; rm -f /etc/nginx/sites-enabled/default; nginx -t; systemctl daemon-reload; systemctl enable --now nginx reactdeploy-api reactdeploy-worker'

STAGE="creating initial administrator"
log "Creating initial administrator"
printf '%s\n' "${ADMIN_PASSWORD}" |
  pct exec "${VMID}" -- bash -lc \
    "set -a; source /etc/reactdeploy/reactdeploy.env; set +a; /opt/reactdeploy/current/.venv/bin/reactdeploy bootstrap-admin --username '${ADMIN_USERNAME}' --password-stdin"
unset ADMIN_PASSWORD

STAGE="verifying local application"
local_healthy=false
for _ in {1..30}; do
  if pct exec "${VMID}" -- curl -fsS http://127.0.0.1:8080/api/health >/dev/null; then
    local_healthy=true
    break
  fi
  sleep 1
done
[[ "${local_healthy}" == true ]] || die "ReactDeploy did not become healthy inside the LXC"

STAGE="creating Cloudflare Tunnel"
log "Creating remotely managed Cloudflare Tunnel"
TUNNEL_SECRET="$(openssl rand 32 | base64 -w0)"
tunnel_payload="$(jq -n --arg name "${TUNNEL_NAME}" --arg secret "${TUNNEL_SECRET}" \
  '{name:$name,tunnel_secret:$secret,config_src:"cloudflare"}')"
tunnel_response="$(cf_api POST "/accounts/${CF_ACCOUNT_ID}/cfd_tunnel" "${tunnel_payload}")"
CREATED_TUNNEL_ID="$(jq -r '.result.id // empty' <<<"${tunnel_response}")"
[[ -n "${CREATED_TUNNEL_ID}" ]] || die "Cloudflare did not return a tunnel ID"
TUNNEL_TOKEN="$(jq -r '.result.token // empty' <<<"${tunnel_response}")"
if [[ -z "${TUNNEL_TOKEN}" ]]; then
  token_response="$(cf_api GET "/accounts/${CF_ACCOUNT_ID}/cfd_tunnel/${CREATED_TUNNEL_ID}/token")"
  TUNNEL_TOKEN="$(jq -r '.result // empty' <<<"${token_response}")"
fi
[[ -n "${TUNNEL_TOKEN}" ]] || die "Cloudflare did not return a tunnel run token"

ingress_payload="$(jq -n --arg host "${PUBLIC_HOSTNAME}" \
  '{config:{ingress:[{hostname:$host,service:"http://127.0.0.1:8080",originRequest:{}},{service:"http_status:404"}]}}')"
cf_api PUT "/accounts/${CF_ACCOUNT_ID}/cfd_tunnel/${CREATED_TUNNEL_ID}/configurations" \
  "${ingress_payload}" >/dev/null
dns_payload="$(jq -n --arg name "${PUBLIC_HOSTNAME}" \
  --arg content "${CREATED_TUNNEL_ID}.cfargotunnel.com" \
  '{type:"CNAME",name:$name,content:$content,proxied:true,ttl:1}')"
if [[ -n "${EXISTING_DNS_ID}" ]]; then
  cf_api PUT "/zones/${CF_ZONE_ID}/dns_records/${EXISTING_DNS_ID}" "${dns_payload}" >/dev/null
else
  cf_api POST "/zones/${CF_ZONE_ID}/dns_records" "${dns_payload}" >/dev/null
fi

printf '%s\n' "${TUNNEL_TOKEN}" > "${TEMP_DIR}/cloudflare-tunnel-token"
pct push "${VMID}" "${TEMP_DIR}/cloudflare-tunnel-token" \
  /etc/reactdeploy/secrets/cloudflare-tunnel-token --perms 0600 --user 0 --group 0
pct exec "${VMID}" -- cp /opt/reactdeploy/current/deploy/systemd/cloudflared-reactdeploy.service \
  /etc/systemd/system/cloudflared-reactdeploy.service
pct exec "${VMID}" -- bash -lc \
  'systemctl daemon-reload && systemctl enable --now cloudflared-reactdeploy.service'
unset CF_API_TOKEN TUNNEL_TOKEN TUNNEL_SECRET DB_PASSWORD APP_SECRET
rm -f -- "${CF_CURL_CONFIG}" "${TEMP_DIR}/cloudflare-tunnel-token" "${TEMP_DIR}/reactdeploy.env"

STAGE="verifying public deployment"
log "Waiting for Cloudflare Tunnel and public DNS"
public_healthy=false
for _ in {1..60}; do
  if curl -fsS --max-time 10 "${PUBLIC_URL}/api/health" >/dev/null 2>&1; then
    public_healthy=true
    break
  fi
  sleep 3
done
[[ "${public_healthy}" == true ]] || die "Public URL did not become healthy; inspect tunnel and DNS status"

LXC_IP="$(pct exec "${VMID}" -- hostname -I | awk '{print $1}')"
STAGE="complete"
printf '\n\033[1;32mReactDeploy installation complete.\033[0m\n'
printf '  URL: %s\n' "${PUBLIC_URL}"
printf '  Administrator: %s\n' "${ADMIN_USERNAME}"
printf '  LXC: %s (%s, %s)\n' "${VMID}" "${LXC_HOSTNAME}" "${LXC_IP:-address pending}"
printf '  Update: pct exec %s -- /usr/local/sbin/update-reactdeploy\n' "${VMID}"
printf '  Clean redeploy: pct exec %s -- /usr/local/sbin/redeploy-reactdeploy\n' "${VMID}"
printf '  Services: pct exec %s -- systemctl status reactdeploy-api reactdeploy-worker cloudflared-reactdeploy\n' "${VMID}"
printf '  Configuration: /etc/reactdeploy inside the LXC\n'
printf '  Persistent data: /var/lib/reactdeploy inside the LXC\n'
