# Domain Concepts & Invariants

## Rules
- Use the project's ubiquitous language precisely: **Guest** (Windows 11 Pro VM), **Host/Runner** (ephemeral `ubuntu-latest`, 4 vCPU / 16 GB), **Container `windows`**, **Sparse Disk** (`ALLOCATE: "N"` + `tar --sparse`), **`STORAGE_DIR`** (`storage/`, `.disk_size`), **`SHARED_DIR`** (`shared/`), **Backup**, **Backup Chunk/Part** (`<prefix>.tar.zst.partNNN`, `1900M` < 2 GB GitHub asset cap), **Release Tag** (`win-YYYYMMDD-HHMMSS` UTC, `sort -r` newest-first), **`SHA256SUMS`**, **`BACKUP_REPO`** (private).
- A **Workflow Run/Cycle** is ~5.5 h: restore → run → final backup at `BACKUP_MINUTES` (default 310) → self-dispatch. `cron: "7 */3 * * *"` is a **Schedule Safety Net**, not the primary driver.
- **Restore** uses a **Candidate Fallback Chain** (`RESTORE_TAG` + 5 newest `win-*`); **Fresh Install** is allowed only when no backups exist, never when backups exist but are unreadable.
- **`FORCE=1`** is required before destructive restore in `scripts/restore.sh`; **Clean Shutdown** (`stop -t 120` scripts / `-t 240` + `sync` workflow) precedes every full snapshot.
- **Retention** keeps the newest 2 `win-*` releases; **Early-Exit Protection** (`ELAPSED < 3600`) prevents saving a broken short run; **Concurrency Serialization** (`windows-desktop`, `cancel-in-progress: false`) prevents cancelling a backup.
- **Public exposure** requires `${#WIN_PASSWORD} -ge 12` plus Caddy HTTP `401` proof; **12-Character Password Gate** guards both `bore` and `cloudflared` tunnels.
- **Access terms:** RDP 3389 TCP/UDP, RDP over Tailscale (`win11-actions`), Web Viewer/noVNC 8006, Caddy Auth Gate 8007 (`basic_auth Matin` + `WIN_PASSWORD`), Quick Tunnel (`*.trycloudflare.com`), Public RDP Tunnel (`bore.pub`), Real RDP Handshake Probe (19-byte negotiation, first byte `03`). `CF_TUNNEL_TOKEN` and RustDesk are documented-only.
- **Security terms:** TPM 2.0 emulated by `dockurr/windows`, NLA disabled (`UserAuthentication=0`), `GODEBUG=http2client=0`, DNS `168.63.129.16`, Throwaway Account / GitHub ToS risk.

## Examples

### Candidate fallback chain and fresh-install boundary (`.github/workflows/windows11-desktop.yml:155-176`)
```bash
CANDS="$RESTORE_TAG $(echo "$list" | grep '^win-' | sort -r | head -5 | tr '\n' ' ')"
if [ -z "$(echo $CANDS)" ]; then
  echo "No backups yet: fresh Windows install"
else
  restored=0
  for CAND in $CANDS; do
    echo "Trying $CAND"
    W="$(mktemp -d)"
    if restore_one "$CAND" "$W"; then
      restored=1
      rm -rf "$W"
      echo "Restored $CAND"
      break
    fi
    echo "$CAND is unusable, trying an older one"
    rm -rf "$W"
  done
  if [ "$restored" != 1 ]; then
    echo "Backups exist but none could be restored. Stopping to protect them."
    exit 1
  fi
fi
```

### Retention and self-dispatch (`.github/workflows/windows11-desktop.yml:363-375`)
```bash
# Keep the newest two backups, delete the rest
gh release list -R "$BACKUP_REPO" --limit 100 --json tagName -q '.[].tagName' \
  | grep '^win-' | sort -r | tail -n +3 \
  | while read -r old; do
      gh release delete "$old" -R "$BACKUP_REPO" --cleanup-tag -y > /dev/null || true
    done || true
```
```yaml
      - name: Start the next run
        if: ${{ !cancelled() && steps.backup.outputs.attempted == 'true' }}
        env:
          GH_TOKEN: ${{ github.token }}
        run: gh workflow run "$GITHUB_WORKFLOW" -R "$GITHUB_REPOSITORY"
```

### Caddy auth gate as the public-access contract (`.github/workflows/windows11-desktop.yml:280-292`)
```bash
HASH="$(printf '%s\n' "$WIN_PASSWORD" | /tmp/caddy hash-password)"
printf '{\n  admin off\n  auto_https off\n}\nhttp://:8007 {\n  bind 127.0.0.1\n  basic_auth {\n    Matin %s\n  }\n  reverse_proxy 127.0.0.1:8006\n}\n' "$HASH" > /tmp/Caddyfile
nohup /tmp/caddy run --config /tmp/Caddyfile --adapter caddyfile > /tmp/caddy.log 2>&1 &
sleep 3
if [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8007/)" != "401" ]; then
  echo "Password page is not working, link NOT published"
  cat /tmp/caddy.log
  exit 0
fi
nohup /tmp/cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8007 > /tmp/cf.log 2>&1 &
```

## Anti-patterns

### Treating README lifecycle claims as the domain contract
```markdown
# BAD: README.md:22-29 claims first backup ~240 min, then every 60 min,
# 6-hour schedule, and backups "on this repo". The workflow implements a single
# final backup at BACKUP_MINUTES (default 310), cron every 3 h, and a PRIVATE
# BACKUP_REPO.
- First backup: ~4 h after start (input `backup_minutes`, default 240).
- Then every 60 min while the job runs.
- Stored as releases `win-YYYYMMDD-HHMMSS` on this repo.
```
Derive operational expectations from `.github/workflows/windows11-desktop.yml` and update `README.md` when the workflow changes.

### Assuming "persistent" means no data-loss risk
```bash
# BAD: .github/workflows/windows11-desktop.yml:134 deletes local storage before
# extraction, and retention at line 365 keeps only 2 backups. A failed upload
# plus a failed restore can lose the desktop state.
rm -rf storage shared
```
Maintain staged/atomic restore and at least one verified rollback backup before pruning.
