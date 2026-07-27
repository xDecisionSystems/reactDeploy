# ReactDeploy

ReactDeploy is a self-hosted control panel for building and sharing React preview sites. It accepts source folders, prebuilt static folders, ZIP archives, and Git repositories. Management requires a secure login; active previews are public at `https://your-host/<project-name>/`.

## Install on Proxmox

Run this single command as `root` on the target Proxmox node:

```bash
(installer="$(mktemp)" && trap 'rm -f "$installer"' EXIT && curl -fsSL https://raw.githubusercontent.com/xDecisionSystems/reactDeploy/main/scripts/setup-proxmox-lxc.sh -o "$installer" && bash "$installer")
```

The interactive installer:

- Creates an unprivileged Debian 13 LXC
- Asks about Proxmox storage, CPU, memory, networking, firewall, startup, and backups
- Installs PostgreSQL, Nginx, Python, Node.js, and the ReactDeploy services
- Clones this repository and deploys the `main` branch by default
- Prompts securely for the first administrator password
- Creates a Cloudflare Tunnel and proxied DNS record
- Verifies the application locally and through its public HTTPS URL

### Cloudflare requirements

The domain must already use Cloudflare authoritative DNS. Create a narrowly scoped API token for the installer with:

- Account-level Cloudflare Tunnel/Connector write access
- Zone-level DNS write access for the selected zone

The installer asks for the Cloudflare account ID, zone ID, API token, tunnel name, and complete HTTPS deployment URL. The broad API token is discarded after setup; only the tunnel-specific run token remains in a protected systemd credential.

### Create the LXC through a restricted deployment account

The initial setup can be started by the `deploy-agent` SSH account without granting it arbitrary `pct` or root-shell access. First, from a trusted checkout on the Proxmox host, run once as `root`:

```bash
scripts/install-proxmox-agent-control.sh --user deploy-agent --vmid 120
```

This installs a root-owned copy of the interactive LXC installer, a strictly allowlisted `/usr/local/sbin/manage-reactdeploy` wrapper, its VMID configuration, and the command-specific sudo policy. Review the scripts before running this privileged installation.

On the programming-agent workstation, copy `.env.proxmox.example` to the ignored `.env.proxmox`, enter the Proxmox host, SSH key, and VMID, then start the installer:

```bash
scripts/proxmox-reactdeploy.sh create
```

Creation remains interactive because it collects Proxmox storage/network choices, the first administrator password, and scoped Cloudflare information. After installation, the same command supports `status`, `check`, `update`, and `health`. The management wrapper never accepts an arbitrary VMID or command.

## Features

- Argon2id administrator login, server-side sessions, and CSRF protection
- Public path-based React previews with SPA routing
- Source-folder, prebuilt-folder, and ZIP uploads
- Vite builds with automatic project base paths
- Compatibility path for Create React App builds
- Git repository projects with manual **Update from Git**
- Optional signed GitHub webhook builds, disabled by default
- Queued background builds with logs and time limits
- Per-project disk quotas and global upload limits
- Atomic artifact replacement that preserves the current site after a failed build
- Pause/start controls with a public maintenance page
- Typed confirmation before permanent deletion
- Database migrations, audit events, and a staged platform updater

## Updating ReactDeploy

Inside the LXC, run:

```bash
sudo update-reactdeploy
```

The updater fetches the newest `main` commit by default, builds it in a new release directory, and runs the backend test suite against it. It then backs up PostgreSQL, briefly stops the ReactDeploy services, runs migrations, switches the live symlink, restarts services, and health-checks the result. Any failure after the backup — a failed migration, service restart, or health check — restores the prior release and, where possible, restores PostgreSQL from the pre-update backup.

Useful modes:

```bash
sudo update-reactdeploy --check
sudo update-reactdeploy --commit <full-commit-sha>
```

## Clean redeploy

If the installed runtime or operating-system packages need to be rebuilt, run:

```bash
sudo redeploy-reactdeploy
```

After requiring a typed confirmation, the command creates recovery backups and then removes and reinstalls the platform releases, Python environment, management frontend, Nginx configuration, systemd units, Git mirror, and temporary build workspaces. It also reinstalls the PostgreSQL, Nginx, cloudflared, Git, Python, and Node.js packages before building a clean release from GitHub.

The PostgreSQL database, user accounts, hosted preview artifacts, `/etc/reactdeploy` configuration, and Cloudflare Tunnel token are preserved. The application and previews are temporarily unavailable during the operation. Recovery backups are retained under `/var/lib/reactdeploy/backups/redeploy/`.

For unattended recovery or an exact release:

```bash
sudo redeploy-reactdeploy --yes
sudo redeploy-reactdeploy --commit <full-commit-sha>
```

## Local development

Requirements: Python 3.11+, Node.js 20.19+, npm, and Git.

```bash
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install -e 'backend[dev]'
npm --prefix frontend ci
npm --prefix frontend run build
printf '%s\n' 'a-secure-password-of-at-least-12-characters' | .venv/bin/reactdeploy bootstrap-admin --username admin --password-stdin
.venv/bin/uvicorn reactdeploy.main:app --app-dir backend --reload
```

Start the build worker in a second terminal:

```bash
.venv/bin/reactdeploy-worker
```

SQLite is used by the example development configuration. The Proxmox installer configures PostgreSQL.

## Validation

```bash
.venv/bin/ruff check backend
.venv/bin/pytest backend/tests
npm --prefix frontend run lint
npm --prefix frontend run build
bash -n scripts/*.sh
```

## Repository layout

```text
backend/                 FastAPI API, worker, models, and migrations
frontend/                React/TypeScript management console
deploy/nginx/            Local reverse-proxy configuration
deploy/systemd/          Hardened API, worker, and tunnel services
scripts/                 Proxmox installer, restricted agent control, updater, and redeployer
APP_PLAN.md              Product and implementation plan
```

## Trust model

Only administrator-approved users can submit projects. Source builds execute package installation and build scripts under a restricted non-root worker account, but they are still trusted-code operations. Do not expose deployment access to untrusted users without moving builds into disposable isolated workers.
