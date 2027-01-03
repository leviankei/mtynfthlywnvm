#!/usr/bin/env bash
set -euo pipefail
: "${FILE:?FILE is required}"
: "${WORK:?WORK is required}"
: "${TAG:?TAG is required}"
: "${BACKUP_REPO:?BACKUP_REPO is required}"

name="$(basename -- "$FILE")"
part="$WORK/$name"
cat > "$part"

ok=0
for i in 1 2 3 4 5; do
  if gh release upload "$TAG" "$part" -R "$BACKUP_REPO" --clobber >&2; then
    ok=1
    break
  fi
  printf 'upload failed for %s (attempt %s/5)\n' "$name" "$i" >&2
  [ "$i" = 5 ] || sleep 15
done

if [ "$ok" != 1 ]; then
  rm -f -- "$part"
  printf 'ERROR: upload failed: %s\n' "$name" >&2
  exit 1
fi

( cd "$WORK" && sha256sum "$name" >> SHA256SUMS )
rm -f -- "$part"
printf 'uploaded %s\n' "$name" >&2
