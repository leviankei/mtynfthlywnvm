# win11-codespace — System Overview

Free persistent Windows 11 Pro desktop on GitHub Actions: real Windows 11 Pro in QEMU/KVM inside Docker, kept alive by a self-chaining backup/restore loop into a **private** backup repository.

## Shape of the system

- **No application language, build system, or test framework.** Everything is Bash (`scripts/*.sh`, inline GitHub Actions `run:` blocks), YAML (`compose.yml`, `.github/workflows/*.yml`), Windows Batch (`oem/install.bat`), and JSON (`.devcontainer/devcontainer.json`).
- **Runtime chain:** `ubuntu-latest` runner (4 vCPU / 16 GB) → Docker Compose → `dockurr/windows` (unpinned image, QEMU/KVM + emulated TPM 2.0, noVNC 8006, RDP 3389) → Windows 11 Pro guest (`Matin`).
- **Persistence chain:** `tar --sparse --exclude='*.iso'` → `zstd -T0 -3` → `split -b 1900M` → `SHA256SUMS` → GitHub Releases on `BACKUP_REPO` via `gh`. `SHA256SUMS` is both integrity proof and authoritative part list; it is uploaded last as the completion marker.
- **Cycle (~5.5 h):** restore newest `win-*` backup → start Windows → wait until `BACKUP_MINUTES` (default 310) → clean shutdown → compress/upload → self-dispatch the next run. `timeout-minutes: 355`, `concurrency.group: windows-desktop` with `cancel-in-progress: false`, and cron `7 */3 * * *` as a safety net.
- **Access channels:** RDP over Tailscale (`win11-actions`), `bore.pub` public RDP relay, Caddy v2.8.4 basic-auth proxy on `127.0.0.1:8007` → noVNC 8006 → cloudflared quick tunnel, plus `scripts/tailscale.sh` (Tailscale Serve). Public channels are gated on `${#WIN_PASSWORD} -ge 12` and `continue-on-error: true`.

## Where to look first

| Concern | Authoritative file |
|---|---|
| Full lifecycle, tunnels, backup, self-dispatch | `.github/workflows/windows11-desktop.yml` |
| Local/Codespace helper scripts | `scripts/common.sh`, `scripts/start.sh`, `scripts/stop.sh`, `scripts/backup.sh`, `scripts/restore.sh`, `scripts/upload_part.sh`, `scripts/tailscale.sh` |
| Guest VM definition | `compose.yml`, `oem/install.bat` |
| Dev Container entry point | `.devcontainer/devcontainer.json` |
| Runner hardware probe | `.github/workflows/probe-runner.yml` |
| Human-facing setup and access | `README.md` |

## Critical constraints

1. **Two parallel implementations exist.** The main workflow calls **none** of `scripts/*.sh`; it reimplements start/backup/restore inline. Their archive layouts are incompatible: the workflow archives `storage shared` from the workspace root and extracts into `.`, while `scripts/backup.sh` cds into `$STORAGE_DIR` and archives `.` (excluding `shared`), and `scripts/restore.sh` extracts into `$STORAGE_DIR`/`$SHARED_DIR`. Never mix `win-*` tags between them without a contract fix.
2. **Never destroy local state before a verified restore.** `restore_one()` currently runs `rm -rf storage shared` before extraction (`.github/workflows/windows11-desktop.yml:134`); prefer staged extraction plus atomic swap.
3. **Backups are protected from poisoned runs.** `BACKUP_REPO` must be private (`isPrivate == true`), a failed `gh release list` aborts instead of falling back to a fresh install, and `ELAPSED < 3600` early-exit prevents saving a broken short run.
4. **Secrets are names only.** `WIN_PASSWORD`, `WIN_USERNAME`, `TS_AUTH_KEY`, `BACKUP_TOKEN`, `BACKUP_REPO`; `GH_TOKEN="$BACKUP_TOKEN"` indirection; no secret values in the repo or logs.
5. **Documentation drift is known.** `README.md` describes a 240-minute first backup, 60-minute repeats, 6-hour schedule, `CF_TUNNEL_TOKEN`, RustDesk 1.5.5, and "this repo" backups; the code implements a single final backup at `BACKUP_MINUTES` (default 310), cron every 3 h, private `BACKUP_REPO`, and no RustDesk/CF_TUNNEL_TOKEN implementation. Trust the workflow over the README.
