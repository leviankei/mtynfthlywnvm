# Runtime & Virtualization Stack

## Rules
- Treat this as an **infrastructure/ops repository**, not an application: Bash (`#!/usr/bin/env bash`, `set -euo pipefail`) plus YAML orchestration; there is no Node/Python/Go/Rust code, build system, or unit test framework.
- Target `ubuntu-latest` GitHub Actions runners (4 vCPU / 16 GB) or a Dev Container with `hostRequirements` of 4 CPU / 16 GB / 32 GB; the guest gets 4 cores and 12 GB RAM.
- Run Windows 11 Pro via `dockurr/windows` (unpinned image) with QEMU/KVM (`/dev/kvm`) and emulated TPM 2.0; never substitute a Server or test image.
- Keep the guest disk sparse end-to-end: `ALLOCATE: "N"` in Compose, `tar --sparse` for backup and restore, and `--exclude='*.iso'` to avoid storing installation media.
- Budget every job against the 6-hour GitHub cap: `timeout-minutes: 355`, `BACKUP_MINUTES` default 310 (max 315), and `GODEBUG=http2client=0` to stabilize long `gh` uploads.
- Serialize runs with `concurrency.group: windows-desktop` and `cancel-in-progress: false` so a backup is never cancelled mid-upload.

## Examples

### Compose guest definition (`compose.yml:1-33`)
```yaml
services:
  windows:
    image: dockurr/windows
    container_name: windows
    environment:
      VERSION: "${WIN_VERSION:-11}"
      DISK_SIZE: "${DISK_SIZE:-64G}"
      # Sparse disk: Windows sees 64G, the file only grows with real data.
      ALLOCATE: "N"
      RAM_SIZE: "${RAM_SIZE:-12G}"
      CPU_CORES: "${CPU_CORES:-4}"
      USERNAME: "${WIN_USERNAME:?missing}"
      PASSWORD: "${WIN_PASSWORD:?missing}"
    devices:
      - /dev/kvm
      - /dev/net/tun
    cap_add:
      - NET_ADMIN
    ports:
      # RDP is reachable over Tailscale; web viewer stays local.
      - "127.0.0.1:8006:8006"
      - "3389:3389/tcp"
    volumes:
      - "${STORAGE_DIR}:/storage"
      - "${SHARED_DIR}:/shared"
      - "./oem:/oem"
    dns:
      - 168.63.129.16
    restart: unless-stopped
    stop_grace_period: 2m
```

### Job-level runtime budget and serialization (`.github/workflows/windows11-desktop.yml:33-65`)
```yaml
  schedule:
    # Safety net only. The job normally starts the next run itself.
    - cron: "7 */3 * * *"

concurrency:
  group: windows-desktop
  cancel-in-progress: false

permissions:
  contents: read
  actions: write

jobs:
  windows:
    runs-on: ubuntu-latest
    timeout-minutes: 355
    env:
      STORAGE_DIR: ${{ github.workspace }}/storage
      SHARED_DIR: ${{ github.workspace }}/shared
      WIN_VERSION: "11"
      DISK_SIZE: ${{ github.event.inputs.disk_size || '64G' }}
      RAM_SIZE: "12G"
      CPU_CORES: "4"
      WIN_USERNAME: Matin
      WIN_PASSWORD: ${{ secrets.WIN_PASSWORD }}
      BACKUP_REPO: ${{ secrets.BACKUP_REPO }}
      BACKUP_MINUTES: ${{ github.event.inputs.backup_minutes || '310' }}
      RESTORE_TAG: ${{ github.event.inputs.restore_tag }}
      TS_AUTH_KEY: ${{ secrets.TS_AUTH_KEY }}
      GH_TOKEN: ${{ secrets.BACKUP_TOKEN }}
      GODEBUG: http2client=0
```

### Dev Container runtime (`.devcontainer/devcontainer.json:1-26`)
```json
{
  "name": "Windows 11",
  "image": "mcr.microsoft.com/devcontainers/base:ubuntu",
  "features": {
    "ghcr.io/devcontainers/features/docker-in-docker:2": { "moby": false },
    "ghcr.io/devcontainers/features/github-cli:1": {}
  },
  "hostRequirements": { "cpus": 4, "memory": "16gb", "storage": "32gb" },
  "containerEnv": { "DISK_SIZE": "32G", "RAM_SIZE": "8G", "CPU_CORES": "4" },
  "forwardPorts": [8006],
  "postCreateCommand": "sudo apt-get update && sudo apt-get install -y zstd cpu-checker && chmod +x scripts/*.sh",
  "postStartCommand": "bash scripts/start.sh || true"
}
```

## Anti-patterns

### Assuming the runner already has KVM, tun, zstd, or free disk
```bash
# BAD: compose.yml:17-21 needs /dev/kvm and /dev/net/tun, and backup needs zstd.
# Skipping host preparation fails on a fresh ubuntu-latest runner.
docker compose up -d
```
Always install the udev rule for `/dev/kvm`, create `/dev/net/tun` with `mknod c 10 200`, install `zstd`/`curl`, and prune host images first (`.github/workflows/windows11-desktop.yml:80-99`).

### Treating "persistent Windows" as a persistent runner
```yaml
# BAD: README.md:3 "Free persistent Windows 11 on GitHub Actions" is achieved by
# backup/restore into BACKUP_REPO, not by a long-lived runner.
runs-on: self-hosted
```
Every run starts on an ephemeral `ubuntu-latest` host; continuity comes solely from the `win-*` release archive.
