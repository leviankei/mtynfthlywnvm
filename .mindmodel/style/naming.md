# Naming Conventions

## Rules
- Name scripts flat lowercase `.sh` files in `scripts/`: `common.sh`, `start.sh`, `stop.sh`, `backup.sh`, `restore.sh`, `upload_part.sh`, `tailscale.sh`.
- Use lowercase `snake_case` for Bash helpers and local variables (`log`, `die`, `need_win_env`, `need_backup_env`, `win_running`, `has_disk`, `was_running`, `fetch_part`, `restore_one`).
- Use `UPPER_SNAKE_CASE` for exported environment variables and tunables (`ROOT`, `STORAGE_DIR`, `SHARED_DIR`, `COMPOSE`, `PART_SIZE`, `INCLUDE_ISO`, `FORCE`, `BACKUP_MINUTES`, `RESTORE_TAG`, `JOB_START`, `TAG`, `WORK`).
- Name release tags `win-YYYYMMDD-HHMMSS` (UTC) for full backups and `shared-YYYYMMDD-HHMMSS` for shared-dir backups; name parts `<prefix>.tar.zst.partNNN` and the manifest `SHA256SUMS`.
- Name the Compose service and container `windows`; name the Tailscale host `win11-actions` in the workflow (`win11-codespace` in `scripts/tailscale.sh`).
- Use 2-space indentation in YAML and JSON, and inline comments for non-obvious constraints (sparse disk, localhost-only viewer, RDP-UDP rationale).

## Examples

### Helper and variable naming (`scripts/common.sh:3-27`)
```bash
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT
export STORAGE_DIR="${STORAGE_DIR:-$ROOT/storage}"
export SHARED_DIR="${SHARED_DIR:-$ROOT/shared}"
COMPOSE=(docker compose -f "$ROOT/compose.yml")

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

need_win_env() {
  : "${WIN_USERNAME:?Codespaces secret WIN_USERNAME is missing}"
  : "${WIN_PASSWORD:?Codespaces secret WIN_PASSWORD is missing}"
}

need_backup_env() {
  : "${BACKUP_REPO:?Codespaces secret BACKUP_REPO is missing}"
  : "${BACKUP_TOKEN:?Codespaces secret BACKUP_TOKEN is missing}"
  export BACKUP_REPO
  export GH_TOKEN="$BACKUP_TOKEN"
  command -v zstd >/dev/null || sudo apt-get install -y zstd
}

win_running() { docker ps --format '{{.Names}}' | grep -qx windows; }
has_disk() { [ -n "$(ls -A "$STORAGE_DIR" 2>/dev/null)" ]; }
```

### Tag, prefix, and part naming (`scripts/backup.sh:5-11`, `.github/workflows/windows11-desktop.yml:316`)
```bash
mode=full
[ "${1:-}" = "--shared" ] && mode=shared
if [ "$mode" = full ]; then prefix=win; src="$STORAGE_DIR"; else prefix=shared; src="$SHARED_DIR"; fi

export TAG="$prefix-$(date -u +%Y%m%d-%H%M%S)"
export WORK
WORK="$(mktemp -d /tmp/bk.XXXXXX)"
```
```bash
TAG="win-$(date -u +%Y%m%d-%H%M%S)"
```

### YAML indentation and inline constraint comments (`compose.yml:5-25`)
```yaml
    environment:
      VERSION: "${WIN_VERSION:-11}"
      DISK_SIZE: "${DISK_SIZE:-64G}"
      # Sparse disk: Windows sees 64G, the file only grows with real data.
      ALLOCATE: "N"
    ports:
      # RDP is reachable over Tailscale; web viewer stays local.
      - "127.0.0.1:8006:8006"
      - "3389:3389/tcp"
```

## Anti-patterns

### Inconsistent hostnames and secret names across surfaces
```bash
# BAD: scripts/tailscale.sh:15 uses --hostname=win11-codespace while
# .github/workflows/windows11-desktop.yml:206 uses --hostname=win11-actions;
# README.md:8 tells users to look for win11-actions.
sudo tailscale up --hostname=win11-codespace --authkey="$TS_AUTH_KEY"
```
Pick one canonical Tailscale hostname and use it in the workflow, script, and README.

### Legacy naming from the Codespaces origin
```bash
# BAD: scripts/common.sh:14,19 says "Codespaces secret ..." even though the
# production runtime is GitHub Actions and Dev Containers.
: "${WIN_USERNAME:?Codespaces secret WIN_USERNAME is missing}"
```
Use neutral wording such as "Required secret WIN_USERNAME is missing".
