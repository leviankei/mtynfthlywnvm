# Shared Components & Contracts

## Rules
- `scripts/common.sh` owns the shared contract: `ROOT`, `STORAGE_DIR`, `SHARED_DIR`, `COMPOSE`, `log`, `die`, `need_win_env`, `need_backup_env`, `win_running`, `has_disk`.
- `compose.yml` owns the guest contract: `dockurr/windows`, `ALLOCATE: "N"`, `DISK_SIZE` default `64G`, `RAM_SIZE` `12G`, `CPU_CORES` `4`, `/dev/kvm`, `/dev/net/tun`, `NET_ADMIN`, `127.0.0.1:8006:8006`, `3389:3389/tcp`, `${STORAGE_DIR}:/storage`, `${SHARED_DIR}:/shared`, `./oem:/oem`, `restart: unless-stopped`, `stop_grace_period: 2m`.
- `oem/install.bat` owns guest first-boot setup: enable RDP (`fDenyTSConnections=0`), disable NLA (`UserAuthentication=0`), open TCP 3389 in Windows Firewall, disable sleep/hibernate/monitor timeouts, write `C:\OEM\setup-complete.txt`.
- `.devcontainer/devcontainer.json` owns the Codespace entry point: Docker-in-Docker + GitHub CLI features, `postCreateCommand` installs `zstd cpu-checker`, `postStartCommand` runs `bash scripts/start.sh || true`.
- `scripts/start.sh` persists the chosen disk size in `$STORAGE_DIR/.disk_size` so restarts reuse the original size; default is `40G` when no marker exists (vs `64G` in Compose/workflow, `32G` in devcontainer).

## Examples

### Shared state and predicates (`scripts/common.sh:3-8`, `26-27`)
```bash
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT
export STORAGE_DIR="${STORAGE_DIR:-$ROOT/storage}"
export SHARED_DIR="${SHARED_DIR:-$ROOT/shared}"
mkdir -p "$STORAGE_DIR" "$SHARED_DIR"
COMPOSE=(docker compose -f "$ROOT/compose.yml")
```
```bash
win_running() { docker ps --format '{{.Names}}' | grep -qx windows; }
has_disk() { [ -n "$(ls -A "$STORAGE_DIR" 2>/dev/null)" ]; }
```

### Disk-size marker and resource sizing (`scripts/start.sh:9-28`)
```bash
mem_gb=$(( $(awk '/MemTotal/{print $2}' /proc/meminfo) / 1024 / 1024 ))
ram=$(( mem_gb - 10 ))
[ "$ram" -lt 4 ] && ram=4
export CPU_CORES="${CPU_CORES:-$(( $(nproc) - 2 ))}"
export RAM_SIZE="${RAM_SIZE:-${ram}G}"

if [ -f "$STORAGE_DIR/.disk_size" ]; then
  export DISK_SIZE="$(cat "$STORAGE_DIR/.disk_size")"
else
  export DISK_SIZE="${DISK_SIZE:-40G}"
fi
```
```bash
echo "$DISK_SIZE" > "$STORAGE_DIR/.disk_size"
log "Starting Windows: CPU=$CPU_CORES RAM=$RAM_SIZE DISK=$DISK_SIZE"
"${COMPOSE[@]}" up -d
```

### Guest power-state contract (`oem/install.bat:6-10`, `.github/workflows/windows11-desktop.yml:189-190`)
```bat
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
powercfg /change monitor-timeout-ac 0
powercfg /hibernate off
echo Setup complete > C:\OEM\setup-complete.txt
```
```bash
# If Windows is shut down from inside, the container must stay stopped
docker update --restart=no windows
```

## Anti-patterns

### Installing zstd without refreshing apt metadata
```bash
# BAD: scripts/common.sh:23 — on a fresh runner/container this can fail to find
# the package because apt-get update was never run in the script.
command -v zstd >/dev/null || sudo apt-get install -y zstd
```
Run `sudo apt-get update -qq` first (as `.github/workflows/windows11-desktop.yml:98-99` and `.devcontainer/devcontainer.json:24` do).

### Assuming compose.yml port bindings are immutable
```bash
# BAD: compose.yml:24 binds 8006 to 127.0.0.1, but
# .github/workflows/windows11-desktop.yml:183 rewrites it to 8006:8006 at runtime.
sed -i 's/127\.0\.0\.1:8006:8006/8006:8006/' compose.yml
```
Make the binding explicit in configuration rather than mutating a tracked file mid-job.
