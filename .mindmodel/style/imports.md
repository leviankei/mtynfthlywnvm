# Sourcing, Composition & Token Indirection

## Rules
- Every script that needs shared helpers starts with `source "$(dirname "${BASH_SOURCE[0]}")/common.sh"` (relative to the script, never a hardcoded absolute path).
- Invoke Compose through the array `COMPOSE=(docker compose -f "$ROOT/compose.yml")` as `"${COMPOSE[@]}"` so paths with spaces stay safe.
- Map `BACKUP_TOKEN` to `GH_TOKEN` in `need_backup_env()` so `gh` authenticates against `BACKUP_REPO`; override `GH_TOKEN` to `github.token` only for self-dispatch on the source repo.
- Double-quote all variable expansions; use `${VAR:-default}` for tunables and `${VAR:?message}` for required values.
- Keep `tailscale.sh` standalone (`set -euo pipefail`, no `common.sh` source) and keep workflow `run:` blocks self-contained since they do not source `scripts/*.sh`.

## Examples

### Sourcing common.sh and invoking the COMPOSE array (`scripts/start.sh:1-3`, `28`, `scripts/stop.sh:1-8`)
```bash
#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need_win_env
```
```bash
"${COMPOSE[@]}" up -d
```
```bash
#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
if win_running; then
  "${COMPOSE[@]}" stop -t 120
  log "Windows stopped, disk kept in $STORAGE_DIR"
else
  log "Windows is not running"
fi
```

### Token indirection (`scripts/common.sh:18-24`, `.github/workflows/windows11-desktop.yml:371-375`)
```bash
need_backup_env() {
  : "${BACKUP_REPO:?Codespaces secret BACKUP_REPO is missing}"
  : "${BACKUP_TOKEN:?Codespaces secret BACKUP_TOKEN is missing}"
  export BACKUP_REPO
  export GH_TOKEN="$BACKUP_TOKEN"
  command -v zstd >/dev/null || sudo apt-get install -y zstd
}
```
```yaml
      - name: Start the next run
        if: ${{ !cancelled() && steps.backup.outputs.attempted == 'true' }}
        env:
          GH_TOKEN: ${{ github.token }}
        run: gh workflow run "$GITHUB_WORKFLOW" -R "$GITHUB_REPOSITORY"
```

### Tunables and required values (`scripts/backup.sh:28-33`, `compose.yml:12-13`)
```bash
[ "${INCLUDE_ISO:-0}" = 1 ] || excl=(--exclude='*.iso')
tar --sparse "${excl[@]}" -cpf - . \
  | zstd -T0 -3 \
  | split -b "${PART_SIZE:-1900M}" -d -a 3 --filter='bash "$ROOT/scripts/upload_part.sh"' - "$prefix.tar.zst.part"
```
```yaml
      USERNAME: "${WIN_USERNAME:?missing}"
      PASSWORD: "${WIN_PASSWORD:?missing}"
```

## Anti-patterns

### Unquoted expansions and hardcoded paths
```bash
# BAD: .github/workflows/windows11-desktop.yml:156,160 uses unquoted $CANDS
# and $CAND, enabling word-splitting/globbing on untrusted restore_tag input.
if [ -z "$(echo $CANDS)" ]; then
...
for CAND in $CANDS; do
```
Quote every expansion and prefer Bash arrays (`mapfile -t cands < <(...)`) over space-separated strings.

### Calling scripts/*.sh from the main workflow
```yaml
# BAD: .github/workflows/windows11-desktop.yml reimplements start/backup/restore
# inline instead of sourcing scripts/common.sh or calling scripts/backup.sh.
# This is the root cause of the archive-layout divergence.
```
Either call the shared scripts from the workflow or extract a single versioned archive library used by both.
