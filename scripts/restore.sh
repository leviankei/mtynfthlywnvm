#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need_backup_env
validate_backup_repo || die "Backup repository validation failed"

mode=full
if [ "${1:-}" = "--shared" ]; then mode=shared; shift; fi
if [ "$mode" = full ]; then prefix=win; else prefix=shared; fi

tag="${1:-}"
if [ "$mode" = full ]; then
  validate_tag "$tag" || die "Invalid restore tag"
elif [ -n "$tag" ] && [[ ! "$tag" =~ ^shared-[0-9]{8}-[0-9]{6}$ ]]; then
  die "Invalid shared restore tag: $tag"
fi

dest="$STORAGE_DIR"
if has_disk && [ "${FORCE:-0}" != 1 ]; then
  die "A Windows disk already exists. Run with FORCE=1 to overwrite it"
fi

work="$(mktemp -d "${TMPDIR:-/tmp}/rs.XXXXXX")"
staging=""
old_dir=""
was_running=0
swapped=0
cleanup() {
  local rc=$?
  trap - EXIT
  if [ -n "$old_dir" ] && [ -d "$old_dir" ] && [ ! -e "$dest" ]; then
    mv -- "$old_dir" "$dest" || true
  fi
  rm -rf -- "$work"
  [ -z "$staging" ] || rm -rf -- "$staging"
  if [ "$swapped" != 1 ] && [ "$was_running" = 1 ]; then
    "${COMPOSE[@]}" start >/dev/null 2>&1 || true
  fi
  exit "$rc"
}
trap cleanup EXIT

download_asset() {
  local asset="$1" i
  for i in 1 2 3 4 5; do
    if gh release download "$tag" -R "$BACKUP_REPO" -p "$asset" -D "$work" --clobber >&2; then
      return 0
    fi
    log "Download of $asset failed (attempt $i/5), retrying"
    [ "$i" = 5 ] || sleep 10
  done
  return 1
}

if [ -z "$tag" ]; then
  if ! releases="$(gh release list -R "$BACKUP_REPO" --limit 200 --json tagName -q '.[].tagName')"; then
    die "Cannot list backups in $BACKUP_REPO (token or network error); refusing fresh install"
  fi
  candidates=()
  while IFS= read -r t; do
    [[ "$t" =~ ^${prefix}-[0-9]{8}-[0-9]{6}$ ]] || continue
    candidates+=("$t")
  done <<<"$releases"
  sorted=()
  if [ "${#candidates[@]}" -gt 0 ]; then
    mapfile -t sorted < <(printf '%s\n' "${candidates[@]}" | sort -r)
  fi
  for cand in "${sorted[@]}"; do
    if is_complete_release "$cand"; then tag="$cand"; break; fi
    log "Skipping incomplete backup tag $cand"
  done
  if [ -z "$tag" ]; then
    if [ "${#candidates[@]}" -eq 0 ] && [ "${ALLOW_FRESH:-0}" = 1 ]; then
      log "No backups exist in $BACKUP_REPO; ALLOW_FRESH=1 set, storage left untouched for fresh install"
      exit 0
    fi
    die "No complete $prefix backup found in $BACKUP_REPO"
  fi
fi

log "Restoring $tag (verified staging swap)"

download_asset SHA256SUMS || die "Failed to download SHA256SUMS for $tag"

if [ -n "${BACKUP_SIGNING_PUBKEY:-}" ]; then
  [ -r "$BACKUP_SIGNING_PUBKEY" ] || die "BACKUP_SIGNING_PUBKEY is not a readable file"
  download_asset SHA256SUMS.sig || die "Failed to download SHA256SUMS.sig"
  openssl dgst -sha256 -verify "$BACKUP_SIGNING_PUBKEY" -signature "$work/SHA256SUMS.sig" "$work/SHA256SUMS" >&2 \
    || die "SHA256SUMS signature verification failed"
fi

download_asset FORMAT || die "Failed to download FORMAT manifest"
fmt="$(tr -d '\r\n' < "$work/FORMAT")"
[ "$fmt" = "win11-codespace-backup-v2" ] || die "Unsupported or invalid FORMAT manifest: $fmt"

parts=()
while IFS= read -r line || [ -n "$line" ]; do
  [ -z "${line//[[:space:]]/}" ] && continue
  [[ "$line" =~ ^[0-9a-fA-F]{64}[[:space:]]+\*?[A-Za-z0-9._-]+$ ]] || die "Malformed SHA256SUMS entry"
  read -r _sum name <<<"$line"
  name="${name#\*}"
  if [[ ! "$name" =~ ^[A-Za-z0-9._-]+$ ]] || [[ "$name" == *..* ]]; then
    die "Unsafe part name in SHA256SUMS: $name"
  fi
  parts+=("$name")
done < "$work/SHA256SUMS"
[ "${#parts[@]}" -gt 0 ] || die "Backup has no parts"
mapfile -t parts < <(printf '%s\n' "${parts[@]}" | sort)

mkdir -p "$work/parts"
cp "$work/SHA256SUMS" "$work/parts/SHA256SUMS"
for p in "${parts[@]}"; do
  ok=0
  for i in 1 2 3 4 5; do
    rm -f -- "$work/parts/$p"
    if gh release download "$tag" -R "$BACKUP_REPO" -p "$p" -D "$work/parts" --clobber >&2; then
      if ( cd "$work/parts" && awk -v target="$p" '{ n=$2; sub(/^\*/, "", n); if (n == target) print }' SHA256SUMS > .verify && [ -s .verify ] && sha256sum -c --status .verify ); then
        ok=1
        break
      fi
    fi
    log "Download or checksum failed for $p (attempt $i/5)"
    [ "$i" = 5 ] || sleep 10
  done
  [ "$ok" = 1 ] || die "Failed to download and verify part $p"
done

dest_parent="$(dirname -- "$dest")"
mkdir -p "$dest_parent"
staging="$(mktemp -d "$dest_parent/.restore-staging.XXXXXX")"

log "Extracting verified stream to staging"
( for p in "${parts[@]}"; do cat "$work/parts/$p"; done ) \
  | zstd -dc \
  | tar --sparse -xpf - --numeric-owner --no-same-owner -C "$staging"
rm -rf -- "$work/parts"

if [ ! -d "$staging/storage" ] || [ -z "$(ls -A "$staging/storage" 2>/dev/null)" ]; then
  die "Restored archive has empty or missing storage/"
fi

while IFS= read -r -d '' entry; do
  rel="${entry#"$staging"/}"
  if [[ "$rel" == /* ]] || [[ "$rel" == *..* ]]; then
    die "Unsafe extracted path: $rel"
  fi
  if [ -L "$entry" ]; then
    resolved="$(readlink -m -- "$entry")"
    case "$resolved" in
      "$staging"|"$staging/"*) ;;
      *) die "Symlink points outside staging: $rel" ;;
    esac
  fi
done < <(find "$staging" -mindepth 1 -print0)

if win_running; then
  was_running=1
  log "Stopping Windows before atomic swap"
  "${COMPOSE[@]}" stop -t 240
fi

old_dir="${dest}.old.$(date +%s)"
if [ -e "$old_dir" ]; then old_dir="${old_dir}.$$"; fi
if [ -e "$dest" ] || [ -L "$dest" ]; then
  mv -- "$dest" "$old_dir"
fi

if ! mv -- "$staging/storage" "$dest"; then
  if [ -d "$old_dir" ]; then mv -- "$old_dir" "$dest" || die "Critical: failed to restore previous storage"; fi
  die "Failed to move verified storage into place"
fi

# Remove old dir and remaining staging data only after the new storage is in place.
if [ -d "$old_dir" ]; then rm -rf -- "$old_dir"; fi
old_dir=""
swapped=1
rm -rf -- "$staging"
staging=""

log "Restore finished: $tag"
if [ "$mode" = full ]; then
  bash "$ROOT/scripts/start.sh"
elif [ "$was_running" = 1 ]; then
  "${COMPOSE[@]}" start
fi
