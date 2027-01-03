#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need_win_env

[ -c /dev/kvm ] || die "/dev/kvm not found, Windows would be extremely slow"
sudo chmod 666 /dev/kvm
log "KVM device present"

mem_kb="$(awk '/MemTotal/{print $2}' /proc/meminfo)"
mem_gb=$(( mem_kb / 1024 / 1024 ))
ram=$(( mem_gb - 10 ))
if [ "$ram" -lt 4 ]; then ram=4; fi
cores=$(( $(nproc) - 2 ))
if [ "$cores" -lt 1 ]; then cores=1; fi
export CPU_CORES="${CPU_CORES:-$cores}"
export RAM_SIZE="${RAM_SIZE:-${ram}G}"

if [ -f "$STORAGE_DIR/.disk_size" ]; then
  DISK_SIZE="$(tr -d '[:space:]' < "$STORAGE_DIR/.disk_size")"
else
  DISK_SIZE="${DISK_SIZE:-40G}"
fi
validate_disk_size "$DISK_SIZE" || die "Invalid DISK_SIZE"
export DISK_SIZE

if ! has_disk && [ "${1:-}" != "--install" ]; then
  log "No Windows disk yet. New install: ./scripts/start.sh --install | Restore: ./scripts/restore.sh"
  exit 0
fi

mkdir -p "$STORAGE_DIR" "$SHARED_DIR"
echo "$DISK_SIZE" > "$STORAGE_DIR/.disk_size"
log "Starting Windows: CPU=$CPU_CORES RAM=$RAM_SIZE DISK=$DISK_SIZE"
"${COMPOSE[@]}" up -d

for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null http://127.0.0.1:8006/; then
    log "Web viewer is up on port 8006"
    exit 0
  fi
  sleep 2
done
docker logs windows 2>&1 | tail -20 >&2 || true
die "Viewer did not answer in 120s, run: docker logs windows"
