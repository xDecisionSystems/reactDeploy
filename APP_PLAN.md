# ReactDeploy: Application and Implementation Plan

## 1. Product summary

ReactDeploy is a secure, self-hosted development platform for uploading, building, publishing, updating, and deleting React websites before they are deployed to their final production environment.

The management application will run in an unprivileged Proxmox LXC created from the Debian 13 template. Its dashboard will show every deployed React project, its current state, preview URL, deployment time, and recent activity. An authenticated user can select **Add webpage**, enter a project name, and either upload a React project or connect a Git repository. The site will be deployed at:

```text
https://www.example.com/<project-name>/
```

All users with deployment access are trusted. Builds may therefore run under a dedicated, restricted worker account in the ReactDeploy LXC. The worker must still be separated from application secrets and other projects to reduce damage from accidental or compromised dependencies.

## 2. Goals

- Make publishing a React site possible without using the command line.
- List all hosted projects and clearly show whether each is queued, building, active, failed, or stopped.
- Serve multiple React single-page applications from one domain using path-based URLs.
- Let users create, manually update, stop, and delete preview sites.
- Support uploaded source projects, uploaded prebuilt static output, and Git repositories.
- Make deployments repeatable and observable while retaining only the current successful artifact.
- Keep project files and metadata persistent across service restarts and application upgrades.
- Provide a secure, documented deployment on Debian 13 in Proxmox LXC.
- Provide an interactive setup script that creates and provisions the LXC.
- Provide a safe update script that deploys the latest GitHub `main` branch by default.
- Publish the application through a Cloudflare Tunnel with DNS managed by Cloudflare.

## 3. Non-goals for the first release

- Running React development servers; previews use production-style static builds.
- Hosting arbitrary backend services supplied by users.
- Executing builds submitted by untrusted public users.
- Kubernetes or a multi-node high-availability platform.
- Custom domains, billing, public user registration, or anonymous management access.
- Long-term artifact retention and rollback to an earlier build.

## 4. Core user experience

### Dashboard

The home page displays project cards or a table with:

- Project name
- Public URL with an **Open site** action
- Status: queued, building, active, failed, or stopped
- Active deployment version
- Last deployed date and deploying user
- Build duration
- Source type: upload or Git
- Actions: view details, update/rebuild, stop/start, and delete

The dashboard should also have search, status filtering, sorting, and a prominent **Add webpage** button.

### Add webpage

Use a short wizard:

1. Enter a project name.
2. Generate and preview the URL slug.
3. Select a source:
   - Upload a source folder
   - Upload a source `.zip` archive
   - Upload a prebuilt `dist`, `build`, or other static-output folder
   - Connect a Git repository and select a branch
4. For Git sources, configure repository access and choose whether automatic webhook rebuilds are enabled. This switch is **off by default**.
5. Detect the project type and package manager from files such as `package.json`, lock files, and build configuration.
6. Confirm detected settings:
   - Install command
   - Build command
   - Output directory, usually `dist` or `build`
   - Optional environment variables
7. Upload or clone and deploy while showing live progress.
8. Run a health check and show the final URL.

Project slugs should be lowercase and limited to letters, numbers, and hyphens. Reserved paths such as `api`, `admin`, `assets`, and `health` must be rejected.

### Project details

Each project page should contain:

- Deployment status and public URL
- Source type and, for Git, a safe repository/branch summary
- Current build metadata and prior job/audit history, but no prior artifacts
- Live build logs
- Build history and audit events
- Build configuration
- Environment-variable names, with secret values hidden
- Storage use and build artifact size
- Actions to update/rebuild, download logs, stop/start, or delete

### Update webpage

- **Uploaded source:** Let the user upload a replacement folder or archive, then build and validate it.
- **Uploaded prebuilt output:** Let the user upload a replacement static-output folder or archive and validate it without running a package build.
- **Git source:** The **Update from Git** button fetches the configured branch and builds the latest selected commit.
- Do not publish in-place. Stage and health-check the replacement first, keep the active site available while it builds, then atomically switch to the replacement.
- After a successful switch, remove the old artifact because only the current version is retained.
- If an update fails, keep the existing active artifact and show the failure logs.

### Delete webpage

- Show the exact project name and URL in a confirmation dialog.
- Require the user to type the project name before permanent deletion.
- Stop serving the path, cancel queued jobs, revoke project webhook secrets, and remove its source checkout, artifact, uploads, and stored credentials.
- Retain only a minimal audit event according to the audit-retention policy.

## 5. Recommended additional features

### Include in the minimum viable product

1. **Secure authentication**
   Require sign-in before any management page or management API is accessible. Disable public registration, hash passwords with Argon2id, use secure server-side sessions, and begin with administrator-created local accounts. Hosted preview routes remain publicly accessible through Cloudflare Tunnel and do not require a ReactDeploy account.

2. **Safe atomic updates**
   Stage and health-check a replacement before switching an atomic `current` symlink. A failed update must leave the active site intact. Delete the replaced artifact after a successful switch; rollback is unavailable because only the current version is retained.

3. **Build logs and useful errors**
   Stream install/build output to the UI and retain it for troubleshooting.

4. **Upload and Git sources**
   Accept source folders/archives, prebuilt static output, and Git repositories. Git updates are user-triggered by default. Offer an **Automatic webhook rebuilds** switch during project creation and in project settings; keep it off by default.

5. **Project validation**
   Validate file type, upload size, archive paths, `package.json`, build output, and slug uniqueness before publishing.

6. **SPA routing support**
   Configure the web server to return each project's `index.html` for client-side routes that do not match a static file.

7. **Base-path handling**
   Sites hosted below `/<project-name>/` must build asset and router URLs using that base path. The deployment form should detect common Vite and Create React App setups and explain any required configuration.

8. **Health checks**
   Verify that the generated `index.html` and referenced assets load before marking a deployment active. The check must fetch through the real reverse-proxy path prefix, not just confirm files exist on disk: request `/<project-name>/` and confirm a `200` with `text/html` content, parse `index.html` for local `<script>`/`<link>` asset references, and fetch at least one referenced JS and one CSS asset (if present) through the same `/<project-name>/...` prefix to confirm the base path was built correctly. A `404` on any asset fetched through the prefixed path fails the health check even if the file exists under the artifact root, since that is the concrete failure mode of a misconfigured base path (see §8).

9. **Stop and safe deletion**
   A stopped project displays a branded maintenance page. Permanent deletion requires typed confirmation. Enforce file/count/size limits and automatically prune replaced artifacts, old workspaces, and expired logs.

   Size limits apply at two levels: a global per-upload/per-archive limit (rejects an oversized single upload before it is written to disk) and a per-project cumulative disk quota covering the current artifact plus its staging replacement. A configurable default quota (for example 500 MB) applies to every project; an administrator may override it per project. A build that would exceed the project's quota fails validation before staging is promoted, leaving the existing active artifact untouched. Global disk-space alerts (§13) remain in place as a second layer against many trusted-but-careless projects collectively exhausting storage, since per-project quotas alone do not bound total usage across all projects.

10. **Backup and restore**
   Back up the database, configuration, secrets, and deployed artifacts. Document and test restoration.

11. **Audit log**
    Record login attempts and every create, update, rebuild, stop, start, settings change, and delete operation.

### Add after the MVP

- Multiple users with administrator, deployer, and viewer roles
- Custom domains and automatic TLS
- Expiring, shareable preview links
- Scheduled deployments
- Notifications for successful or failed builds
- Per-project deployment tokens for CI/CD
- Project import/export
- Metrics for deployment count, duration, failures, disk use, and HTTP traffic
- Optional server-side compression and cache-control presets
- API keys and a documented command-line client

## 6. Proposed architecture

```text
Browser
   |
   v
Cloudflare DNS and Tunnel
   |
   v
Nginx reverse proxy / static server
   |-- /                         ReactDeploy management UI
   |-- /api/*                    Backend API
   |-- /<project-name>/*         Published static React artifacts
   |
   v
Backend API ---- PostgreSQL
   |
   +---- Job queue ---- Build worker ---- current artifact storage
                            |
                            +---- Git clone/fetch for Git-backed projects
```

### Components

- **Management frontend:** React with TypeScript and Vite.
- **Backend API:** FastAPI or a comparable typed web framework.
- **Database:** PostgreSQL for users, projects, build jobs, and audit records.
- **Job processing:** A background worker so uploads and builds do not block API requests. PostgreSQL-backed jobs are sufficient initially; Redis can be added if scheduling needs grow.
- **Static web server:** Nginx for management routing, per-project static files, SPA fallbacks, and maintenance pages. Cloudflare handles public TLS.
- **External ingress:** `cloudflared` connects outward from the LXC to a Cloudflare-managed tunnel. Cloudflare manages the public DNS record and edge TLS.
- **Git integration:** A restricted checkout service used by the worker. Store deploy keys or access tokens encrypted, mask credentials in logs, and verify webhook signatures when automation is enabled.
- **Artifact storage:** A persistent filesystem volume containing the current artifact plus a temporary staged replacement during updates.
- **Service management:** `systemd` units for the API and worker.

The management UI itself should be built once and served as static files. Preview projects should also be served as static artifacts; no `vite`, `react-scripts`, or Node development server should remain running for each site.

Authentication middleware must protect the management interface and API without intercepting public `/<project-name>/` preview routes. Public preview access grants no access to project source, build logs, settings, credentials, or administrative actions.

### Suggested filesystem layout

```text
/opt/reactdeploy/                  application releases
/etc/reactdeploy/                 non-secret configuration
/etc/reactdeploy/secrets/         root-readable secrets
/var/lib/reactdeploy/uploads/     temporary validated uploads
/var/lib/reactdeploy/work/        temporary build workspaces
/var/lib/reactdeploy/projects/
  <project-id>/
    repository/                   Git checkout, when applicable
    current/                      active static artifact
    staging/                      temporary replacement during an update
/var/log/reactdeploy/             application/build logs if not journal-only
```

Temporary uploads and workspaces should be removed after a configurable retention period. Project identity should use an internal UUID rather than trusting a user-provided path.

## 7. Build and deployment workflow

1. Authenticate and authorize the user.
2. Reserve a unique project slug in the database for a new project, or lock the existing project for an update.
3. Obtain input using exactly one configured source:
   - Stream an uploaded source or prebuilt artifact into a new job directory.
   - Clone the selected Git repository and branch for a new project.
   - On **Update from Git**, fetch the remote branch and check out the newest commit.
   - Accept a signed webhook event only when automatic rebuilds are enabled for that project.
4. For uploads, reject absolute paths, `..` traversal, escaping symlinks, excessive file counts, and oversized content.
5. For source projects, detect the package manager from the lock file and require frozen/locked dependency installation. Skip install/build for a prebuilt static artifact.
6. Create a build-job record with `queued` status.
7. For source projects, run install and build under the dedicated worker account with:
   - A non-root user
   - CPU, memory, process, disk, and time limits
   - No access to application secrets or other projects
   - A read-only base environment
   - Restricted or disabled outbound network after dependency installation
8. Validate the configured or uploaded static output and inspect the generated assets.
9. Copy the result into a temporary staging directory.
10. Health-check the staged result by serving it through a path-prefixed route and fetching `index.html` plus at least one referenced JS/CSS asset through that prefix, per the health-check contract in §5.8.
11. Atomically replace the current artifact while keeping it available until the switch succeeds.
12. Mark the job successful and remove the replaced artifact. If any prior step fails, preserve the current artifact.

Only one build per project should publish at a time. Retrying the same job should not create conflicting active artifacts.

### Build trust model

All authenticated deployers are trusted for this development platform. The MVP can build under a dedicated, locked-down worker account in the ReactDeploy LXC. Resource limits, workspace separation, and secret isolation remain required to protect availability and reduce accidental exposure.

Disposable build LXCs or VMs are not required for the stated trusted-user scope. Revisit that decision before allowing public registration, outside contributors, or other untrusted code.

### Git behavior and credentials

- Store repository URL, selected branch, last deployed commit, and whether webhook automation is enabled.
- Default **Automatic webhook rebuilds** to off. With it off, remote pushes do nothing until a user presses **Update from Git**.
- When enabled, create a high-entropy per-project webhook secret, verify every signature, accept only supported push events for the configured branch, and rate-limit build creation.
- Prefer a read-only deploy key for a single private repository. If a provider access token is used, request read-only repository permissions and encrypt it at rest.
- Never put credentials in clone URLs, process arguments, API responses, or build logs.
- Prevent concurrent webhook and manual jobs from publishing out of order.

## 8. Path-based hosting requirements

Hosting at `www.example.com/<project-name>` affects both asset URLs and React routing.

- The build must use `/<project-name>/` as its public base path.
- React Router should use a matching `basename`, or the site should use hash routing.
- Static requests should first look for a real artifact and otherwise fall back to that project's `index.html`.
- Requests to `/api`, management assets, and reserved system paths must be matched before project routes.
- The canonical public URL should include a trailing slash:

```text
https://www.example.com/<project-name>/
```

The product should show a compatibility warning when it finds root-relative paths that will likely break below a project prefix. Supporting subdomains such as `<project-name>.apps.example.com` later would reduce base-path problems.

### Recommended first-release toolchain support

Support these inputs in this order:

1. **Prebuilt static folders** as a toolchain-independent escape hatch.
2. **Vite React projects** as the primary source-build workflow. Vite produces static output and officially supports setting a nested public base path, which fits `/<project-name>/` hosting well.
3. **Create React App projects** on a best-effort compatibility basis because existing projects may still use it. Do not recommend it for new projects: the React team has deprecated Create React App.
4. **Next.js static export** in a later release. Next.js can generate an `out` directory for static hosting, but server-dependent features are unsupported in export mode and require framework-specific validation.

The first release should therefore officially support prebuilt output and Vite. It may recognize Create React App and show guided compatibility warnings. Unsupported frameworks can still deploy by uploading their prebuilt static output.

References: [Vite static deployment and base paths](https://vite.dev/guide/static-deploy.html), [React: Sunsetting Create React App](https://react.dev/blog/2025/02/14/sunsetting-create-react-app), and [Next.js static exports](https://nextjs.org/docs/pages/guides/static-exports).

## 9. Initial API outline

```text
POST   /api/auth/login
POST   /api/auth/logout
GET    /api/auth/session
GET    /api/projects
POST   /api/projects
GET    /api/projects/{project_id}
PATCH  /api/projects/{project_id}
POST   /api/projects/{project_id}/updates/upload
POST   /api/projects/{project_id}/updates/git
GET    /api/projects/{project_id}/jobs
GET    /api/jobs/{job_id}
GET    /api/jobs/{job_id}/logs
POST   /api/projects/{project_id}/start
POST   /api/projects/{project_id}/stop
DELETE /api/projects/{project_id}
POST   /api/webhooks/git/{project_id}
GET    /api/health
```

Large uploads should use streaming multipart handling rather than loading the complete archive into memory. Log streaming can use Server-Sent Events; it is simpler than bidirectional WebSockets for this use case.

## 10. Data model

### User

- ID
- Email or username
- Password hash
- Role
- Created date and last login
- Disabled flag

### Project

- ID
- Display name
- Unique slug
- Status
- Build configuration
- Source type: uploaded source, uploaded prebuilt output, or Git
- Current artifact and current build ID
- Disk quota, defaulting to the global configured value and optionally overridden by an administrator
- Git repository URL, selected branch, last deployed commit, and webhook-enabled flag when applicable
- Reference to encrypted Git credentials and webhook secret when applicable
- Owner/creator
- Created and updated dates

### Build job

- ID and project ID
- Trigger type: initial, manual upload, manual Git update, or webhook
- Source commit or uploaded content hash
- Status
- Build command and output directory
- Current artifact size when successful
- Created by
- Queued, started, and completed dates
- Failure summary

### Build log

- Build-job ID
- Sequence number
- Timestamp
- Stream and message

### Audit event

- Actor
- Action
- Target type and ID
- Timestamp
- Request metadata
- Result

Secrets should be encrypted at rest using a key stored outside the database. Never return secret values to the frontend after creation.

## 11. Proxmox LXC deployment plan

The repository must contain three primary root-run operational scripts:

```text
scripts/setup-proxmox-lxc.sh
scripts/update-reactdeploy.sh
scripts/redeploy-reactdeploy.sh
```

`setup-proxmox-lxc.sh` runs on the Proxmox host and creates a new LXC. `update-reactdeploy.sh` is installed inside the LXC at `/usr/local/sbin/update-reactdeploy` and deploys application updates from GitHub. `redeploy-reactdeploy.sh` is installed as `/usr/local/sbin/redeploy-reactdeploy` and rebuilds the installed platform and its supporting services from scratch inside the existing LXC.

For programming-agent access, the repository also contains a root-installed, allowlisted Proxmox controller and an agent-side SSH client. The controller locks creation and management to the configured VMID and fixed operations; it never accepts an arbitrary `pct` command. Its one-time installer places root-owned copies on the Proxmox host and grants the `deploy-agent` Linux account passwordless sudo access only to `/usr/local/sbin/manage-reactdeploy`. LXC creation remains interactive so infrastructure choices, the administrator password, and Cloudflare credentials are not committed to the repository.

None of these scripts should contain environment-specific secrets, a hard-coded GitHub repository URL, or a hard-coded password. Shell scripts should use strict error handling, validate every value, quote variables, log high-level actions without logging secrets, and stop immediately when a required step fails.

### Container

- Create an **unprivileged** LXC from the Debian 13 template.
- Assign a fixed IP or DHCP reservation.
- Start with 2–4 vCPU, 4 GB RAM, and storage sized for source uploads, Git checkouts, dependency caches, staging space, and one current artifact per project.
- Put persistent application data on a dedicated Proxmox-backed mount point so it can be backed up independently.
- Enable only the LXC features actually needed. Do not enable nesting merely for convenience.
- Apply OS security updates and enable Proxmox backups/snapshots according to the recovery policy.

### Interactive setup script

The setup script must:

1. Confirm that it is running as root on a Proxmox host and that required commands such as `pct` and `pvesh` are available.
2. Prompt for, validate, and display a redacted summary of:
   - Proxmox target node, when running in a cluster
   - LXC VM ID, with the next available ID as the default
   - LXC hostname
   - Debian 13 template storage and template selection
   - Root-disk storage, filesystem, and size
   - Optional dedicated application-data mount-point storage, size, and backup flag
   - CPU cores and memory
   - Swap size
   - Network bridge
   - Optional VLAN tag
   - Whether the Proxmox network firewall is enabled for the LXC
   - DHCP or static IP configuration, including gateway and DNS when static
   - DNS search domain
   - Whether the LXC starts automatically when the Proxmox node boots
   - Startup order and delay, when automatic startup is enabled
   - Optional Proxmox resource pool, tags, and description
   - GitHub repository HTTPS or SSH URL
   - Public/private repository authentication mode; for a private repository, a read-only deploy key or fine-grained read-only token
   - Git branch to deploy, defaulting to `main`
   - Initial administrator username or email
   - Initial administrator password, entered silently twice
   - Cloudflare account ID
   - Cloudflare zone ID
   - A narrowly scoped Cloudflare API token, entered silently
   - Tunnel name
   - Complete public deployment URL, such as `https://reactdeploy.example.com`
3. Ask for final confirmation before creating any Proxmox or Cloudflare resources.
4. Verify that the requested VM ID and LXC hostname are unused, the selected storages support the required content types, the bridge and optional VLAN are valid on the target node, the selected static address is not obviously in use, and the public deployment URL is valid.
5. Refresh the Proxmox appliance catalog, find the Debian 13 standard template, and download it to the selected template storage when it is not already present.
6. Create and start the unprivileged LXC using explicit `pct` arguments.
7. Wait for networking, then install OS packages, PostgreSQL, Git, the supported Node.js runtime, the Python/runtime dependencies, Nginx, and `cloudflared`.
8. Clone the configured GitHub repository into an initial staged application release.
9. Create the database, restricted service users, persistent directories, configuration, and hardened systemd services.
10. Run database migrations and build the management frontend.
11. Create the first application user as an administrator.
12. Derive the public hostname from the deployment URL and configure the Cloudflare Tunnel, hostname route, and proxied DNS record.
13. Start the services and verify the API, dashboard, a static test route, and Cloudflare tunnel health.
14. Print the final URL, LXC ID/IP, service status commands, update command, and configuration/backup locations.

If setup fails after creating the LXC, print the exact failed stage and recovery instructions. Do not automatically destroy the LXC or Cloudflare resources, because doing so could remove evidence needed for diagnosis or delete resources the user wants to keep.

### Proxmox setup experience

Before prompting, the installer should query Proxmox and present detected choices instead of requiring users to type internal IDs:

- Available cluster nodes
- Next unused VM ID
- Storages that support container templates
- Storages that support container root directories or volumes
- Existing Debian 13 templates
- Network bridges on the selected node
- Resource pools

Offer a **recommended defaults** option and an **advanced configuration** option. Recommended defaults should be 2 CPU cores, 4 GB RAM, 1 GB swap, automatic startup enabled, Proxmox firewall enabled, DHCP networking, and a root disk large enough for the application plus temporary builds. The setup summary must estimate required disk space and warn when the chosen storage lacks reasonable free-space headroom.

The following are fixed safety choices and are not presented as convenience switches:

- The LXC is unprivileged.
- Nesting is disabled unless a future documented feature requires it.
- Privileged device passthrough is disabled.
- The database and application data live on persistent storage included in backups.

When a dedicated application-data mount point is selected, mount it at `/var/lib/reactdeploy` and ensure its Proxmox backup flag is enabled by default. The generated settings should be written to a root-readable installation record so an administrator can reproduce the container without storing passwords, API tokens, tunnel tokens, or private Git credentials in that record.

### Initial administrator creation

- The first user created during setup has the `administrator` role.
- Read the password with hidden terminal input and require confirmation.
- Enforce the same password policy used by the website.
- Pass the password to a one-time application bootstrap command through standard input or a protected file descriptor.
- Hash it with Argon2id inside the application before inserting the user.
- Never place the plaintext password in a command argument, environment file, shell history, setup log, Git repository, or database.
- The bootstrap command must refuse to create a second initial administrator after users already exist. Additional administrators are created through the authenticated administration UI.

### Cloudflare Tunnel provisioning

The installer should create a remotely managed tunnel through the Cloudflare API. The Cloudflare API token must be limited to the selected account and zone with:

- Account-level Cloudflare Tunnel/Connector write access
- Zone-level DNS write access

The installer derives the hostname from the deployment URL, uses the token to create the tunnel, sets an ingress rule from that hostname to the LXC-local reverse proxy, and creates a proxied CNAME pointing to `<tunnel-id>.cfargotunnel.com`. The ingress configuration must end with a catch-all `http_status:404` rule.

The deployment URL must use `https`, contain a hostname within the selected Cloudflare zone, and contain no username, password, query, fragment, or non-root path. Normalize it without a trailing slash and save it as the application's canonical external URL for redirects, secure-cookie settings, generated project links, and webhook callback URLs.

Only the tunnel-specific run token should remain on the LXC. Store it in a root-owned, mode `0600` credential file or systemd credential. Remove the broader Cloudflare API token from temporary files and process memory as soon as provisioning finishes. A remotely managed tunnel requires only its tunnel token to run; rotating that token must be documented.

The setup script must verify:

- The domain is already active in Cloudflare and Cloudflare is authoritative for its DNS.
- The hostname derived from the deployment URL is unused or the user has explicitly approved replacing its existing DNS record.
- The LXC can make outbound connections to Cloudflare, including the required tunnel traffic.
- `cloudflared` is installed from a trusted Cloudflare package source.
- The tunnel service is healthy and the public HTTPS URL returns the application.

The application origin should listen only on loopback or the LXC's private interface. No public inbound port-forward is required for web traffic. Hosted preview routes are intentionally public through the tunnel. The management interface and API still require ReactDeploy authentication.

References: [Cloudflare Tunnel API setup](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel-api/), [Cloudflare tunnel tokens](https://developers.cloudflare.com/tunnel/advanced/tunnel-tokens/), and [Cloudflare API token permissions](https://developers.cloudflare.com/fundamentals/api/reference/permissions/).

### Network

- Publish web traffic only through Cloudflare Tunnel; do not expose the LXC web port directly to the internet.
- Restrict SSH to the administration network and use key authentication.
- Keep PostgreSQL bound to localhost when it runs in the same LXC.
- Let Cloudflare terminate public TLS. The local reverse proxy may use plain HTTP on loopback because traffic reaches it through the local `cloudflared` process.
- Use Cloudflare DNS for the selected application hostname.

### Services

- `reactdeploy-api.service`
- `reactdeploy-worker.service`
- `cloudflared.service`
- PostgreSQL
- Nginx

Each custom service should use a non-root account, a restrictive `umask`, and systemd hardening such as `NoNewPrivileges`, protected system directories, and an explicit set of writable paths.

### GitHub application update script

`update-reactdeploy` updates the ReactDeploy platform itself; it is separate from the buttons that update user-hosted React projects.

The script must:

1. Require root and acquire an exclusive `flock` so two updates cannot overlap.
2. Read the repository URL and optional tracked branch from `/etc/reactdeploy/update.conf`. Use `main` when the branch setting is absent or blank.
3. Confirm that the configured remote is the expected GitHub repository and contains no embedded credentials.
4. Fetch the remote branch and determine the exact target commit.
5. Exit successfully without restarting anything when that commit is already deployed.
6. Back up the database and configuration before changing the application.
7. Export or check out the target commit into a new versioned staging directory rather than running `git pull` in the live release.
8. Install dependencies from lock files, run backend tests, build the management frontend, and validate the release.
9. Put the application into a brief maintenance state if required for a database migration.
10. Run forward database migrations and record the schema/version state.
11. Atomically switch `/opt/reactdeploy/current` to the staged release.
12. Restart the API and worker, then health-check the local API, dashboard, tunnel service, and public URL.
13. On an application or health-check failure, restore the prior application symlink and restart services. Never attempt an unsafe automatic database downgrade; restore the pre-update database backup when the migration cannot be rolled back safely.
14. Retain a small configurable number of ReactDeploy platform releases and update backups. This platform-release retention is separate from the one-artifact policy for user-hosted sites.
15. Log the old commit, new commit, migration result, health checks, and final result without logging secrets.

Supported usage:

```text
sudo update-reactdeploy
sudo update-reactdeploy --check
sudo update-reactdeploy --commit <full-git-commit>
```

`--check` reports whether a newer commit exists without changing the system. The normal command deploys the latest commit from `main` by default, or from the explicitly configured branch when the installer/operator overrides that default. `--commit` supports a deliberate deployment or recovery using an exact commit that exists on the configured remote.

For stronger supply-chain control, a later enhancement can require signed commits or deploy only signed GitHub release tags. The initial implementation should at minimum use immutable commit IDs in logs and releases, never execute repository code as root, and use read-only GitHub credentials when the repository is private.

### Clean in-LXC redeploy script

`redeploy-reactdeploy` is the recovery path for a damaged or inconsistent platform installation. It must clearly warn about downtime, require an explicit typed confirmation unless `--yes` is supplied, and acquire the same exclusive lock as the normal updater.

Before removing anything, it stops new build activity, cancels non-terminal jobs, and creates timestamped recovery backups of PostgreSQL, `/etc/reactdeploy`, and the current platform release. It then removes all platform release directories and Python environments, the local Git mirror, ReactDeploy Nginx configuration, ReactDeploy systemd units, the management frontend/backend installation, uploads in progress, and temporary build workspaces. It reinstalls the required PostgreSQL, Nginx, cloudflared, Git, Python, and Node.js packages and builds a clean release from the configured GitHub branch (`main` by default).

The normal redeploy deliberately preserves the PostgreSQL database, user accounts, current hosted project artifacts, configuration, update settings, and Cloudflare Tunnel token. It is not a factory reset. After reinstalling the application, Nginx, and systemd units, it must verify the local API, local frontend, tunnel service, and public URL before reporting success. Recovery backups are retained separately from normal platform-update backups.

Supported usage:

```text
sudo redeploy-reactdeploy
sudo redeploy-reactdeploy --yes
sudo redeploy-reactdeploy --commit <full-git-commit>
```

## 12. Security checklist

- Use an unprivileged LXC and non-root service users.
- Require authentication for every management page and API route, including read-only project and log endpoints.
- Disable public registration; create accounts through an administrator-only workflow.
- Add CSRF protection when using cookie sessions.
- Use secure, HTTP-only, same-site cookies and rate-limit login attempts.
- Hash passwords with Argon2id and require a reasonable minimum password length.
- Enforce upload size, file count, extracted size, build time, and process limits, plus a per-project cumulative disk quota (see §5.9).
- Prevent Zip Slip, path traversal, unsafe symlinks, and archive decompression bombs.
- Never expose build workspaces, source files, `.env` files, or logs through static routes.
- Redact credentials and tokens from logs.
- Encrypt private Git credentials and webhook secrets at rest, verify webhook signatures, and use read-only repository access.
- Validate Git repository URLs and block unsafe local/file protocols and access to sensitive network destinations.
- Pin dependencies with lock files and scan them for known vulnerabilities.
- Give build jobs no access to the database password, session secret, TLS keys, or other project directories.
- Add security headers while allowing project-specific static asset requirements.
- Back up data and test restore procedures.
- Keep an append-only audit trail for sensitive operations.

## 13. Observability and operations

- Readiness endpoint that checks required dependencies
- Liveness endpoint that checks the API process
- Structured logs with request, project, and job IDs
- Disk-space alerts before builds exhaust storage
- Metrics for queue depth, build duration, failure rate, artifact size, and HTTP status
- Configurable log, upload, workspace, and build-history retention; retain only the current successful artifact
- A cleanup job that reports what it removes
- A runbook for failed builds, full disks, database recovery, and failed updates

## 14. Implementation phases

### Phase 0: decisions and prototype

- Record the trusted-user threat model and keep public registration disabled.
- Confirm FastAPI/PostgreSQL and Nginx as the initial stack.
- Prove that two sample Vite/React apps work correctly below different URL prefixes.
- Test source-folder, prebuilt-folder, and `.zip` uploads.
- Prove read-only Git clone, branch selection, and manual pull/rebuild.
- Confirm the current-artifact-only policy and decide log, job-history, and backup retention.
- Prototype Cloudflare API tunnel creation, ingress configuration, DNS creation, and tunnel-health verification with a least-privilege token.
- Define the GitHub repository layout, runtime lock files, migration command, build command, and health-check contract used by the update script.

### Phase 1: deployable skeleton

- Create the backend, database migrations, management frontend, and production configuration.
- Implement secure local authentication and project create, read, update, and guarded delete operations.
- Add the one-time initial-administrator bootstrap command.
- Add dashboard status data.
- Package API and worker as hardened systemd services.
- Implement and test `setup-proxmox-lxc.sh` against a disposable Proxmox LXC.
- Provision Cloudflare Tunnel and DNS from the installer and verify edge HTTPS.
- Implement and test `update-reactdeploy.sh`, including no-op, failed-build, failed-health-check, and recovery paths.
- Implement and test `redeploy-reactdeploy.sh`, including backup creation, clean service/runtime replacement, and post-redeploy health checks.

### Phase 2: deployment pipeline

- Implement streamed source/prebuilt uploads and archive validation.
- Add Vite detection, package-manager detection, configurable build settings, and prebuilt-output handling.
- Implement queued background builds, limits, log streaming, output validation, and health checks.
- Publish replacements through staging and an atomic `current` switch, then remove the replaced artifact.
- Configure static and SPA routing per project.

### Phase 3: Git and safe operations

- Add Git repository setup, encrypted read-only credentials, branch selection, and the manual **Update from Git** action.
- Add the optional webhook rebuild switch, signed webhook endpoint, branch filtering, and job deduplication. Keep the switch off by default.
- Add build history, stop/start with a branded maintenance page, and guarded permanent deletion.
- Add audit events, cleanup jobs, storage reporting, and backup/restore.
- Exercise failure cases: canceled uploads, timed-out builds, invalid output, low disk space, service restart, and failed health check.

### Phase 4: hardening and automation

- Add roles, secret handling, rate limits, security headers, and dependency scanning.
- Add metrics and alerts.
- Add optional unattended update checks without enabling automatic deployments by default.
- Reassess disposable isolated build workers only if untrusted users are introduced.

### Phase 5: optional improvements

- CI/CD deployment tokens
- Notifications
- Expiring, shareable preview links
- Custom domains

## 15. MVP acceptance criteria

- An anonymous user cannot access the management UI or protected management API.
- An anonymous visitor can open an active hosted preview through its public Cloudflare Tunnel URL without signing in.
- Setup prompts silently for the first user's password, creates that user as an administrator, and does not persist the plaintext password.
- The initial administrator can securely sign in and sign out.
- The dashboard lists every project and its accurate state and URL.
- A user can create a uniquely named project from uploaded source, uploaded prebuilt output, or a Git repository.
- A Git project uses the selected branch and does not rebuild after a push by default.
- Pressing **Update from Git** fetches the newest commit and starts a build.
- If automatic webhook rebuilds are enabled, only a correctly signed push for the selected branch starts a build.
- A user can replace an uploaded site's source or prebuilt output through an update action.
- The UI displays queued and live build progress without freezing the API.
- A successful build is available at its project path over HTTPS.
- Refreshing a nested client-side route works.
- A failed update does not interrupt the active site.
- A successful update removes the replaced artifact and retains only the current artifact.
- A stopped project displays the branded maintenance page.
- A confirmed delete stops serving the URL and removes all project files and credentials.
- The user can inspect current and prior job logs, subject to the configured log-retention policy.
- Upload and archive attacks are rejected by validation and limits.
- Services recover after an LXC restart.
- Database and artifacts can be restored from a documented backup.
- Running the setup script on Proxmox creates an unprivileged Debian 13 LXC, installs the application, creates its first administrator, provisions the Cloudflare Tunnel/DNS route, and verifies the public URL.
- Before creating the LXC, setup displays detected Proxmox nodes, compatible storages, templates, bridges, pools, and the next available VM ID, then asks the operator to confirm the selected settings.
- Setup supports both recommended defaults and advanced storage, resource, network, firewall, and startup settings.
- The setup script refuses conflicting VM IDs, hostnames, and DNS records unless the operator explicitly resolves or approves them.
- `update-reactdeploy --check` reports whether the configured GitHub branch has a newer commit without changing the deployment.
- Running `update-reactdeploy` stages and validates the latest GitHub commit before switching the live application.
- A failed platform update leaves or restores a healthy prior application release and reports any database recovery action required.
- Running `redeploy-reactdeploy` creates recovery backups, removes and reinstalls the full platform runtime and supporting service configuration, preserves hosted sites and accounts, and verifies the rebuilt public deployment.

## 16. Confirmed decisions and remaining infrastructure questions

### Confirmed

- All authenticated deployers are trusted.
- Public registration is disabled and the management application requires secure login.
- The platform accepts source projects and prebuilt static-output folders.
- Projects can use uploads or a Git repository as their source.
- Git updates are manual by default; webhook-triggered rebuilds are an opt-in per-project switch.
- Only the current successful artifact is retained. Failed staged builds do not replace it.
- Stopped sites display a branded maintenance page.
- The platform is a development/testing environment used before final production deployment.
- Vite and prebuilt static output are the recommended official first-release targets. Create React App receives compatibility support; Next.js static export can follow later.
- The project source is stored in GitHub.
- A Proxmox-host setup script creates and provisions the unprivileged Debian 13 LXC.
- The setup script interactively collects Proxmox node, storage, disk, CPU, memory, swap, bridge, VLAN, firewall, IP/DNS, startup, pool, tag, and backup settings.
- Setup prompts securely for the first user and creates that user as an administrator.
- A root-run update script fetches and deploys the latest GitHub `main` branch by default using staged, health-checked releases; an explicit configuration can override the branch.
- Cloudflare manages public DNS and edge TLS, and the application is published through Cloudflare Tunnel.
- Setup prompts for the Cloudflare account ID, zone ID, scoped API token, tunnel name, and complete public deployment URL.
- Hosted preview sites are public through Cloudflare Tunnel; management pages and protected APIs still require application login.

### Still to determine during provisioning

1. What is the GitHub repository URL, and is it public or private?
2. Which complete Cloudflare-managed deployment URL should be used?
3. Where will Proxmox backups and application-level backups be stored?
4. Which Proxmox template storage, root-disk storage, network bridge, and IP settings should be the installer defaults?
