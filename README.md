# win11-codespace

Free persistent Windows 11 on GitHub Actions: real Windows 11 Pro running in QEMU/KVM inside Docker, not a Server or test image.

- 4 vCPU / 12 GB RAM for the guest (runner has 4 vCPU / 16 GB)
- Sparse disk, default 64 GB (the file grows only with real data)
- Keeps itself alive with one verified backup per run and automatic restore of the newest complete backup

## Remote access

**1. RDP over Tailscale (default, private)**
1. Install Tailscale on your device and sign in with the same account as `TS_AUTH_KEY`.
2. In the Tailscale admin console (tailscale.com/admin) find the machine `win11-codespace`.
3. Connect with Microsoft Remote Desktop to `<tailscale-ip>:3389`, user `Matin`, password `WIN_PASSWORD`.

**2. Browser noVNC (opt-in, password protected)**
Off by default. To enable, run the workflow with `public_tunnels: true`. Caddy adds HTTP basic auth (user `Matin`, password `WIN_PASSWORD`) in front of the noVNC viewer, and a cloudflared quick tunnel publishes it at a random `trycloudflare.com` URL that changes every run.
The endpoint is intentionally not printed in job logs by default; set `LOG_PUBLIC_ENDPOINTS=1` to display it.

**3. Public RDP via bore.pub (opt-in)**
Off by default. Requires both `public_tunnels: true` and `public_rdp: true`. Network Level Authentication (NLA) is enabled and `WIN_PASSWORD` must be strong (>= 12 characters). The `bore.pub` address is intentionally not printed in job logs by default; set `LOG_PUBLIC_ENDPOINTS=1` to display it.

Only enable public tunnels when you understand that anyone with the address and password can reach the desktop.

## Backup and restore

- **One backup per run**, starting at `backup_minutes` (default 310, max 315). Windows is stopped cleanly first.
- The run **self-dispatches the next run only after a verified complete backup**. A `7 */3 * * *` cron schedule is a safety net (every 3 hours), and concurrency serializes runs so a job never interrupts an in-progress backup.
- Sparse tar + zstd, split into **1900 MB chunks** to stay under GitHub's 2 GB release-asset cap, with `SHA256SUMS`.
- Releases named `win-YYYYMMDD-HHMMSS` (UTC) are stored in the **separate PRIVATE repo** configured by `BACKUP_REPO` — not in this repo.
- Restore downloads every chunk, verifies `SHA256SUMS` and archive `FORMAT`, and only swaps in the extracted data atomically after it passes verification; corrupt or incomplete backups are skipped in favor of an older complete one. Retention keeps the newest **2 complete** backups.
- Optional signing: set `BACKUP_SIGNING_KEY` (openssl Ed25519 private key PEM) and `BACKUP_SIGNING_PUBKEY` to sign and verify backup checksums.
- Manual restore: Actions > windows11-desktop > Run workflow > set `restore_tag` (leave empty for the newest complete backup).

## One-time setup

1. If you are not `greatkingmtx`, fork this repo (public, so the runner is the larger 4-vCPU type).
2. Create a **private** repo to hold backups (with a README so it is initialized), e.g. `greatkingmtx/win-state`.
3. Set these required secrets (Settings > Secrets and variables > Actions):
   - `WIN_PASSWORD` — password for Windows user `Matin`; use at least 12 characters (required for public tunnels)
   - `TS_AUTH_KEY` — Tailscale auth key with **Reusable** enabled (**Ephemeral** recommended)
   - `BACKUP_TOKEN` — fine-grained PAT with Contents: read/write on `BACKUP_REPO` only
   - `BACKUP_REPO` — `owner/name` of the PRIVATE backup repo, e.g. `greatkingmtx/win-state`
   - Optional: `BACKUP_SIGNING_KEY` (openssl Ed25519 private key PEM) and `BACKUP_SIGNING_PUBKEY` (matching public key)
4. Actions > windows11-desktop > Run workflow.

Public access is opt-in per run via `public_tunnels: true`; public RDP additionally requires `public_rdp: true`.

### Workflow inputs

| Input | Default | Meaning |
|---|---|---|
| `restore_tag` | empty | Backup tag to restore; empty = newest complete backup |
| `disk_size` | `64G` | VM disk size (fresh install only) |
| `backup_minutes` | `310` | Minute after job start when the single backup begins (max 315) |
| `public_tunnels` | `false` | Publish browser noVNC via Caddy basic auth + cloudflared |
| `public_rdp` | `false` | Publish RDP via bore.pub (also requires `public_tunnels: true`) |

## Security posture and risks

- RDP and noVNC listen on `127.0.0.1` by default; RDP is exposed over Tailscale. NLA is enabled.
- Pinned container image digest, action SHAs, and verified tool checksums; no hardcoded secrets — all credentials come from GitHub Actions secrets.
- GitHub's 6-hour job limit is a hard cap; the single backup is scheduled to complete before it.
- GitHub's Terms forbid using Actions as a personal desktop; a documented outcome is account suspension. Use a throwaway account.
- Windows 11 requires TPM 2.0: dockur emulates it automatically, no action needed.
