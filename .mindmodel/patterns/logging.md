# Logging & Diagnostics

## Rules
- In `scripts/*.sh`, log through `log()` (`[HH:MM:SS]` UTC prefix) and fail through `die()` (`ERROR: ...` on stderr); never print secret values, only secret names.
- In workflow steps, use plain `echo` progress lines with elapsed minutes, attempt numbers, and tag names; print `docker logs windows 2>&1 | tail -N` on startup failure or early exit.
- Emit connection info explicitly (Tailscale IP, noVNC port 8006, RDP port 3389, user `Matin`, "password = WIN_PASSWORD") without echoing the password itself.
- Send per-part download/checksum output to stderr (`>&2`) when stdout is piped into `zstd -dc | tar`, so the archive stream stays clean.
- Treat public tunnel URLs as sensitive capability links: the workflow currently prints `Friend's RDP address` and `Friend's noVNC link` to job logs; avoid widening this further.

## Examples

### UTC-prefixed logging (`scripts/common.sh:10-11`, `scripts/start.sh:27-37`)
```bash
log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
```
```bash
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
die "Viewer did not answer in 120s, run: docker logs windows"
```

### Progress and diagnostics during the RDP wait (`.github/workflows/windows11-desktop.yml:231-237`)
```bash
for i in $(seq 1 225); do
  if probe; then echo "RDP answers after about $((i*20/60)) min"; exit 0; fi
  if [ $((i % 12)) = 0 ]; then echo "$((i*20/60)) min elapsed"; docker logs windows 2>&1 | tail -2; fi
  sleep 20
done
echo "RDP not answering yet, continuing anyway"
exit 0
```

### Keeping stdout clean while streaming a restore (`scripts/restore.sh:31-38`)
```bash
{
  for p in "${parts[@]}"; do
    gh release download "$tag" -R "$BACKUP_REPO" -p "$p" -D "$work" --clobber >&2
    ( cd "$work" && grep "  $p\$" SHA256SUMS | sha256sum -c - >&2 )
    cat "$work/$p"
    rm -f "$work/$p"
  done
} | zstd -dc | tar --sparse -xpf - -C "$dest"
```

## Anti-patterns

### Printing secret values or auth keys in logs or CLI arguments
```bash
# BAD: .github/workflows/windows11-desktop.yml:206 passes the auth key on the
# command line; scripts/tailscale.sh:15 does the same. Never echo $TS_AUTH_KEY,
# $WIN_PASSWORD, or $BACKUP_TOKEN, and prefer --authkey-file or env input.
sudo tailscale up --hostname=win11-actions --authkey="$TS_AUTH_KEY" --accept-routes=false || echo "Tailscale unavailable"
```

### Documenting a step name that does not exist
```markdown
# BAD: README.md:13 tells users to expand "Web access via cloudflared" and use
# "WEB URL", but .github/workflows/windows11-desktop.yml:266 is named
# "Public noVNC link (password protected)" and prints "Friend's noVNC link: ...".
```
Keep run-log instructions in `README.md` synchronized with the actual step names and output labels.
