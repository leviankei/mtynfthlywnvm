#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STORAGE_DIR="${STORAGE_DIR:-$ROOT/storage}"
SHARED_DIR="${SHARED_DIR:-$ROOT/shared}"
BACKUP_REPO="${BACKUP_REPO:-}"
BACKUP_TOKEN="${BACKUP_TOKEN:-${GH_TOKEN:-}}"
COMPOSE=(docker compose -f "$ROOT/compose.yml")

log() { printf '%s\n' "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

need_backup_env() {
  command -v zstd >/dev/null 2>&1 || die "zstd is required but not installed"
  command -v gh >/dev/null 2>&1 || die "gh is required but not installed"
  [ -n "${BACKUP_TOKEN:-}" ] || die "BACKUP_TOKEN (or GH_TOKEN) is required"
  [ -n "${BACKUP_REPO:-}" ] || die "BACKUP_REPO is required"
  export GH_TOKEN="$BACKUP_TOKEN"
  export BACKUP_TOKEN BACKUP_REPO
}

need_win_env() {
  [ -n "${WIN_USERNAME:-}" ] || die "WIN_USERNAME is required"
  [ -n "${WIN_PASSWORD:-}" ] || die "WIN_PASSWORD is required"
}

validate_backup_repo() {
  [[ "${BACKUP_REPO:-}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || return 1
  return 0
}

validate_disk_size() {
  local size="${1:-${DISK_SIZE:-}}"
  [[ "$size" =~ ^[0-9]+[GM]$ ]]
}

validate_tag() {
  local tag="${1:-}"
  [ -z "$tag" ] || [[ "$tag" =~ ^win-[0-9]{8}-[0-9]{6}$ ]]
}

has_disk() {
  [ -d "$STORAGE_DIR" ] && find "$STORAGE_DIR" -maxdepth 2 -type f \( -name '*.qcow2' -o -name '*.img' -o -name 'data' -o -name '*.raw' \) -print -quit | grep -q .
}

win_running() {
  "${COMPOSE[@]}" ps --status running --services 2>/dev/null | grep -qx 'windows'
}

is_complete_release() {
  local tag="$1" assets
  assets="$(gh release view "$tag" -R "$BACKUP_REPO" --json assets -q '.assets[].name' 2>/dev/null)" || return 1
  grep -qx 'FORMAT' <<<"$assets" || return 1
  grep -qx 'SHA256SUMS' <<<"$assets" || return 1
  return 0
}