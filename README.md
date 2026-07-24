# reactDeploy

Run the installer as `root` on the Proxmox host:

```bash
(installer="$(mktemp)" && trap 'rm -f "$installer"' EXIT && curl -fsSL https://raw.githubusercontent.com/xDecisionSystems/reactDeploy/main/scripts/setup-proxmox-lxc.sh -o "$installer" && bash "$installer")
```
