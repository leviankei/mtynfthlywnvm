# Error Handling

## Rules
- Start every Bash script with `#!/usr/bin/env bash` and `set -euo pipefail`; in workflow `run:` blocks that need manual control, explicitly set `set +e` / `set -o pipefail` (`.github/workflows/windows11-desktop.yml:103-104`, `301`).
- Use `die()` from `common.sh` for fatal script errors (prints `ERROR: %s` to stderr, exits 1); use `echo ...; exit 1` in workflow steps.
- Bound every network operation with a 5-try retry loop and `sleep 10`–`15`; use 2–3 outer attempts for compression and release listing.
- Use `|| true` / `continue-on-error: true` only for best-effort steps (tunnels, disk cleanup, retention pruning), never for backup integrity or restore verification.
- Protect backups from poisoned runs: abort if `gh release list` fails, abort if no candidate restores, abort if the VM died before `BACKUP_MINUTES` with `ELAPSED < 3600`, and exit before retention pruning if any upload fails.
- Clean temporary work with `trap 'rm -rf "$WORK"' EXIT` and print `docker logs windows | tail` on startup or early-exit failure.

## Examples

### Fatal helper and bounded retry (`scripts/common.sh:10-11`, `scripts/upload_part.sh:7-12`)
```bash
log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
```
```bash
for i in 1 2 3 4 5; do
  if gh release upload "$TAG" "$part" -R "$BACKUP_REPO" --clobber; then break; fi
  [ "$i" = 5 ] && { echo "upload failed: $name" >&2; exit 1; }
  sleep 15
done
rm -f "$part"
```

### Early-exit protection before saving (`.github/workflows/windows11-desktop.yml:304-319`)
```bash
while [ "$(date +%s)" -lt "$END" ] && [ -n "$(docker ps -q -f name=windows)" ]; do
  sleep 20
done

ELAPSED=$(( $(date +%s) - JOB_START ))
if [ "$(date +%s)" -lt "$END" ] && [ "$ELAPSED" -lt 3600 ]; then
  echo "Windows stopped after only $((ELAPSED/60)) min. Not saving anything, something is wrong."
  docker logs windows 2>&1 | tail -40
  exit 1
fi

echo "attempted=true" >> "$GITHUB_OUTPUT"
TAG="win-$(date -u +%Y%m%d-%H%M%S)"
docker compose stop -t 240 || true
sync
```

### Refusing a fresh install when backups are unreadable (`.github/workflows/windows11-desktop.yml:150-175`)
```bash
if [ "$ok" != 1 ]; then
  echo "Cannot list backups (token or network). Stopping instead of risking a fresh install."
  exit 1
fi
...
if [ "$restored" != 1 ]; then
  echo "Backups exist but none could be restored. Stopping to protect them."
  exit 1
fi
```

## Anti-patterns

### Setting the self-dispatch flag before upload succeeds
```bash
# BAD: .github/workflows/windows11-desktop.yml:315 sets attempted=true before
# compression/upload (lines 323-360). A failed backup still chains a new run,
# which can loop on a broken backup repo.
echo "attempted=true" >> "$GITHUB_OUTPUT"
```
Set `attempted=true` only after `SHA256SUMS` uploads successfully, or gate `Start the next run` on an explicit success output.

### Swallowing errors in critical paths
```bash
# BAD: .github/workflows/windows11-desktop.yml:337 uses `|| true` on release create
# and line 368 uses `|| true` on retention pruning; combined with a silent failure
# this can mask a broken token while still reporting success.
gh release create "$TAG" -R "$BACKUP_REPO" --title "$TAG" --notes "auto backup" > /dev/null || true
```
Keep `|| true` for cleanup only; fail loudly when the release or any part upload fails.
