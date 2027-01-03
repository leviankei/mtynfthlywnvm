# Backup & Restore Data Flow

## Rules
- Archive sparsely and split below GitHub's 2 GB release-asset cap: `tar --sparse --exclude='*.iso' -cpf - ... | zstd -T0 -3 | split -b 1900M -d -a 3`.
- Name full backups `win-YYYYMMDD-HHMMSS` (UTC) and shared backups `shared-YYYYMMDD-HHMMSS`; name parts `<prefix>.tar.zst.partNNN` (3-digit zero-padded).
- Write `SHA256SUMS` in `$WORK` as both integrity proof and authoritative part list (`awk '{print $2}' SHA256SUMS | sort`), and upload it **last** as the completion marker.
- Use `--clobber` on every `gh release upload` / `gh release download` for idempotency across retries.
- Restore via candidate fallback chain: explicit `RESTORE_TAG` plus the 5 newest `win-*` tags (`sort -r | head -5`); verify each part with `sha256sum -c` before streaming `cat parts | zstd -dc | tar --sparse -xpf -`.
- Retain only the newest 2 `win-*` releases (`gh release list --limit 100 | grep '^win-' | sort -r | tail -n +3` → `gh release delete --cleanup-tag -y`), and only after all uploads succeed.

## Examples

### Workflow backup: materialized parts, 2 compression attempts, 5 upload retries (`.github/workflows/windows11-desktop.yml:321-361`)
```bash
WORK="$(mktemp -d)"
made=0
for attempt in 1 2; do
  rm -f "$WORK"/win.tar.zst.part*
  if tar --sparse --exclude='*.iso' -cpf - storage shared \
       | zstd -T0 -3 \
       | split -b 1900M -d -a 3 - "$WORK/win.tar.zst.part"; then
    if [ -s "$WORK/win.tar.zst.part000" ]; then made=1; break; fi
  fi
  echo "compression attempt $attempt failed"
done
[ "$made" = 1 ] || { echo "Compression failed twice"; exit 1; }

( cd "$WORK" && sha256sum win.tar.zst.part* > SHA256SUMS )
gh release create "$TAG" -R "$BACKUP_REPO" --title "$TAG" --notes "auto backup" > /dev/null || true
for part in "$WORK"/win.tar.zst.part*; do
  ok=0
  for i in 1 2 3 4 5; do
    if gh release upload "$TAG" "$part" -R "$BACKUP_REPO" --clobber > /dev/null; then ok=1; break; fi
    sleep 15
  done
  if [ "$ok" != 1 ]; then echo "upload failed: $(basename "$part")"; up=0; break; fi
done
```

### Script backup: streaming split with `--filter` (`scripts/backup.sh:27-35`)
```bash
excl=()
[ "${INCLUDE_ISO:-0}" = 1 ] || excl=(--exclude='*.iso')

cd "$src"
tar --sparse "${excl[@]}" -cpf - . \
  | zstd -T0 -3 \
  | split -b "${PART_SIZE:-1900M}" -d -a 3 --filter='bash "$ROOT/scripts/upload_part.sh"' - "$prefix.tar.zst.part"

gh release upload "$TAG" "$WORK/SHA256SUMS" -R "$BACKUP_REPO" --clobber
```

### Checksum-verified restore and candidate chain (`.github/workflows/windows11-desktop.yml:108-140`, `155-171`)
```bash
fetch_part() {
  local tag="$1" p="$2" w="$3" n
  for n in 1 2 3 4 5; do
    rm -f "$w/$p"
    if gh release download "$tag" -R "$BACKUP_REPO" -p "$p" -D "$w" --clobber \
       && ( cd "$w" && grep "  $p\$" SHA256SUMS | sha256sum -c --status - ); then
      return 0
    fi
    sleep 10
  done
  return 1
}
```
```bash
CANDS="$RESTORE_TAG $(echo "$list" | grep '^win-' | sort -r | head -5 | tr '\n' ' ')"
for CAND in $CANDS; do
  echo "Trying $CAND"
  W="$(mktemp -d)"
  if restore_one "$CAND" "$W"; then
    restored=1
    rm -rf "$W"
    echo "Restored $CAND"
    break
  fi
  echo "$CAND is unusable, trying an older one"
  rm -rf "$W"
done
```

## Anti-patterns

### Assuming identical archive layout across implementations
```bash
# BAD: scripts/backup.sh:30-33 archives '.' from $STORAGE_DIR only;
# .github/workflows/windows11-desktop.yml:325 archives 'storage shared' from root.
# Both emit win.tar.zst.partNNN under the same win- tag namespace.
```
Version the manifest (e.g. `ARCHIVE_VERSION=2` inside `SHA256SUMS`) and reject incompatible archives before extraction.

### Pruning retention before upload verification
```bash
# BAD: .github/workflows/windows11-desktop.yml:363-368 deletes old releases
# after `up=1` is set, but `attempted=true` was already emitted at line 315.
# If a later step fails or self-dispatch loops, rollback depth is already gone.
gh release list -R "$BACKUP_REPO" --limit 100 --json tagName -q '.[].tagName' \
  | grep '^win-' | sort -r | tail -n +3 \
  | while read -r old; do gh release delete "$old" -R "$BACKUP_REPO" --cleanup-tag -y > /dev/null || true; done
```
Only prune after the new `SHA256SUMS` is uploaded and the next run has restored successfully.
