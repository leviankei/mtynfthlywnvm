# File Organization & Implementation Boundary

## Rules
- Keep a flat layout: lowercase `scripts/*.sh` with shared helpers in `scripts/common.sh`, `compose.yml` at root, `oem/install.bat` for guest first-boot setup, `.devcontainer/devcontainer.json` for Codespaces, and root `README.md`.
- Put every reusable Bash helper in `scripts/common.sh` (`log`, `die`, `need_win_env`, `need_backup_env`, `win_running`, `has_disk`, `COMPOSE`, `ROOT`, `STORAGE_DIR`, `SHARED_DIR`).
- Treat `.github/workflows/windows11-desktop.yml` as the production lifecycle implementation and `scripts/*.sh` as the local/Codespace implementation; when changing behavior, update **both** or explicitly reconcile their contract.
- Keep generated state out of git via `.gitignore`: `storage/`, `shared/`, `*.iso`, `*.zst`, `*.part*`, `.env`, `oem/rustdesk-password.txt`.
- Use 2-space YAML indentation, a single `services: windows:` map, inline comments for sparse disk and localhost-only viewer binding, and explicit `devices`/`cap_add`.

## Examples

### Shared helper module (`scripts/common.sh:1-27`)
```bash
#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT
export STORAGE_DIR="${STORAGE_DIR:-$ROOT/storage}"
export SHARED_DIR="${SHARED_DIR:-$ROOT/shared}"
mkdir -p "$STORAGE_DIR" "$SHARED_DIR"
COMPOSE=(docker compose -f "$ROOT/compose.yml")

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
```

### Guest OEM first-boot script (`oem/install.bat:1-10`)
```bat
@echo off
reg add "HKLM\SYSTEM\CurrentControlSet\Control\Terminal Server" /v fDenyTSConnections /t REG_DWORD /d 0 /f
reg add "HKLM\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp" /v UserAuthentication /t REG_DWORD /d 0 /f
netsh advfirewall firewall set rule group="@FirewallAPI.dll,-28752" new enable=Yes
netsh advfirewall firewall add rule name="RDP-TCP-3389" dir=in action=allow protocol=tcp localport=3389 enable=yes
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
powercfg /change monitor-timeout-ac 0
powercfg /hibernate off
echo Setup complete > C:\OEM\setup-complete.txt
```

### Ignored runtime artifacts (`.gitignore:1-7`)
```gitignore
storage/
shared/
*.iso
*.zst
*.part*
.env
oem/rustdesk-password.txt
```

## Anti-patterns

### Letting workflow and scripts drift
```bash
# BAD: .github/workflows/windows11-desktop.yml:183-186 mutates compose.yml at runtime
sed -i 's/127\.0\.0\.1:8006:8006/8006:8006/' compose.yml
sed -i 's|^\( *\)- "3389:3389/tcp"|&\n\1- "3389:3389/udp"|' compose.yml
# compose.yml:23 still claims "# RDP is reachable over Tailscale; web viewer stays local."
```
Encode the runtime port bindings in Compose (or a dedicated override file) instead of `sed`-patching tracked YAML; otherwise local `scripts/start.sh` and workflow runs boot different network postures from the same file.

### Leaving stale artifacts in the ignore list
```gitignore
# BAD: .gitignore:7 — oem/rustdesk-password.txt is stale; RustDesk is not installed
# by oem/install.bat, yet README.md:18-22 documents it as installed.
oem/rustdesk-password.txt
```
Remove stale entries and documentation together with the feature they referred to.
