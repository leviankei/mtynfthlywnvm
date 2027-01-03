#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need_backup_env
validate_backup_repo || die "Backup repository validation failed"

mode=full
if [ "${1:-}" = "--shared" ]; then mode=shared; fi
if [ "$mode" = full ]; then prefix=win; else prefix=shared; fi

if [ -n "${BACKUP_SIGNING_KEY:-}" ]; then
  [ -r "$BACKUP_SIGNING_KEY" ] || die "BACKUP_SIGNING_KEY is not a readable file"
  command -v openssl >/dev/null 2>&1 || die "openssl is required for backup signing"
fi

if [ ! -d "$ROOT/storage" ] || [ -z "$(ls -A "$ROOT/storage" 2>/dev/null)" ]; then
  die "No Windows disk in $ROOT/storage to back up"
fi
mkdir -p "$ROOT/shared"
[ ! -e "$ROOT/FORMAT" ] || die "Unexpected pre-existing file $ROOT/FORMAT"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/bk.XXXXXX")"
export WORK
was_running=0
format_created=0
cleanup() {
  local rc=$?
  trap - EXIT
  rm -rf -- "$WORK"
  if [ "$format_created" = 1 ]; then rm -f -- "$ROOT/FORMAT"; fi
  if [ "$was_running" = 1 ] && [ "$rc" -ne 0 ]; then
    log "Restarting Windows after failed backup"
    "${COMPOSE[@]}" start || printf 'ERROR: failed to restart Windows\n' >&2
  fi
  exit "$rc"
}
trap cleanup EXIT

upload_asset() {
  local file="$1" i
  for i in 1 2 3 4 5; do
    if gh release upload "$TAG" "$file" -R "$BACKUP_REPO" --clobber >&2; then
      return 0
    fi
    log "Asset upload failed ($(basename "$file"), attempt $i/5)"
    [ "$i" = 5 ] || sleep 15
  done
  return 1
}

prune_backups() {
  local list t complete_count=0
  local -a complete=() to_delete=()
  if ! list="$(gh release list -R "$BACKUP_REPO" --limit 200 --json tagName -q '.[].tagName')"; then
    log "WARNING: could not list releases for retention; keeping all releases"
    return 0
  fi
  while IFS= read -r t; do
    [[ "$t" =~ ^${prefix}-[0-9]{8}-[0-9]{6}$ ]] || continue
    complete+=("$t")
  done <<<"$list"
  [ "${#complete[@]}" -gt 0 ] || return 0
  mapfile -t complete < <(printf '%s\n' "${complete[@]}" | sort -r)

  for t in "${complete[@]}"; do
    if is_complete_release "$t"; then
      complete_count=$((complete_count + 1))
      if [ "$complete_count" -le 2 ]; then continue; fi
      to_delete+=("$t")
    fi
  done

  if [ "${#to_delete[@]}" -gt 0 ]; then
    for t in "${to_delete[@]}"; do
      if gh release delete "$t" -R "$BACKUP_REPO" --cleanup-tag -y >/dev/null 2>&1; then
        log "Deleted old complete backup $t"
      else
        log "WARNING: failed to delete old release $t"
      fi
    done
  fi

  # Keep incomplete tags uncounted and untouched so they never evict good backups.
}

if win_running; then was_running=1; fi
log "Stopping Windows cleanly before backup"
"${COMPOSE[@]}" stop -t 240
sync

TAG="${prefix}-$(date -u +%Y%m%d-%H%M%S)"
export TAG
gh release create "$TAG" -R "$BACKUP_REPO" --title "$TAG" --notes "$mode backup" >/dev/null

printf 'win11-codespace-backup-v2\n' > "$WORK/FORMAT"
printf 'win11-codespace-backup-v2\n' > "$ROOT/FORMAT"
format_created=1

upload_asset "$WORK/FORMAT" || die "Failed to upload FORMAT asset"

: > "$WORK/SHA256SUMS"
excl=()
if [ "${INCLUDE_ISO:-0}" != 1 ]; then excl=(--exclude='*.iso'); fi

log "Archiving and uploading $TAG"
tar -C "$ROOT" --sparse "${excl[@]}" -cpf - storage shared FORMAT \
  | zstd -T0 -3 \
  | split -b "${PART_SIZE:-1900M}" -d -a 3 --filter="bash \"$ROOT/scripts/upload_part.sh\"" - win.tar.zst.part

[ -s "$WORK/SHA256SUMS" ] || die "Backup produced no verified parts"

if [ -n "${BACKUP_SIGNING_KEY:-}" ]; then
  openssl dgst -sha256 -sign "$BACKUP_SIGNING_KEY" -out "$WORK/SHA256SUMS.sig" "$WORK/SHA256SUMS" \
    || die "Failed to sign SHA256SUMS"
fi

upload_asset "$WORK/SHA256SUMS" || die "Failed to upload SHA256SUMS"
if [ -n "${BACKUP_SIGNING_KEY:-}" ]; then
  upload_asset "$WORK/SHA256SUMS.sig" || die "Failed to upload SHA256SUMS.sig"
fi

prune_backups
log "Backup finished: $BACKUP_REPO tag=$TAG"
