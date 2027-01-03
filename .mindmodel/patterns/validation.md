# Validation & Safety Guards

## Rules
- Validate required secrets at the boundary with `${VAR:?message}` (`need_win_env`, `need_backup_env`, `compose.yml:12-13`); never hardcode secret values.
- Enforce `BACKUP_REPO` privacy before any upload: `gh repo view "$BACKUP_REPO" --json isPrivate -q .isPrivate` must equal `true`.
- Gate public exposure on `${#WIN_PASSWORD} -ge 12` and verify Caddy returns HTTP `401` before starting cloudflared.
- Guard destructive restore with `FORCE=1` and `has_disk()` in `scripts/restore.sh`; stop the VM with `stop -t 120` before touching `$STORAGE_DIR`.
- Validate workflow inputs before interpolation: `restore_tag` must match `^win-[0-9]{8}-[0-9]{6}$` (or be empty), `backup_minutes` must be an integer within `0..315`, `disk_size` must match `^[0-9]+[GM]B?$`.
- Verify every downloaded part against its `SHA256SUMS` line before feeding it to the decompression pipeline; require a non-empty `storage/` after extraction.

## Examples

### Required-secret guards (`scripts/common.sh:13-24`, `compose.yml:12-13`)
```bash
need_win_env() {
  : "${WIN_USERNAME:?Codespaces secret WIN_USERNAME is missing}"
  : "${WIN_PASSWORD:?Codespaces secret WIN_PASSWORD is missing}"
}
```
```yaml
      USERNAME: "${WIN_USERNAME:?missing}"
      PASSWORD: "${WIN_PASSWORD:?missing}"
```

### Private backup repo check (`.github/workflows/windows11-desktop.yml:69-78`)
```bash
echo "JOB_START=$(date +%s)" >> "$GITHUB_ENV"
if [ -z "$BACKUP_REPO" ]; then echo "Secret BACKUP_REPO is empty"; exit 1; fi
PRIV="$(gh repo view "$BACKUP_REPO" --json isPrivate -q .isPrivate)"
if [ "$PRIV" != "true" ]; then
  echo "BACKUP_REPO must be a PRIVATE repo that the token can access"
  exit 1
fi
echo "Backup repo is private and reachable"
```

### Password gate, Caddy 401 proof, and FORCE guard (`.github/workflows/windows11-desktop.yml:269-288`, `scripts/restore.sh:16-22`)
```bash
if [ "${#WIN_PASSWORD}" -lt 12 ]; then
  echo "Link NOT started: WIN_PASSWORD must be at least 12 characters"
  exit 0
fi
...
if [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8007/)" != "401" ]; then
  echo "Password page is not working, link NOT published"
  cat /tmp/caddy.log
  exit 0
fi
```
```bash
if [ "$mode" = full ]; then
  if has_disk && [ "${FORCE:-0}" != 1 ]; then
    die "A Windows disk already exists. Run with FORCE=1 to overwrite it"
  fi
  if win_running; then "${COMPOSE[@]}" stop -t 120; fi
  if [ "${FORCE:-0}" = 1 ]; then find "$dest" -mindepth 1 -delete; fi
fi
```

## Anti-patterns

### Unvalidated workflow inputs interpolated into shell
```bash
# BAD: .github/workflows/windows11-desktop.yml:21-33, 62, 155-167, 302-314
CANDS="$RESTORE_TAG $(echo "$list" | grep '^win-' | sort -r | head -5 | tr '\n' ' ')"
if [ -z "$(echo $CANDS)" ]; then
...
for CAND in $CANDS; do
```
`restore_tag` and `backup_minutes` are untrusted dispatch inputs; unquoted `$CANDS`/`$CAND` word-splitting allows injection and path traversal. Validate with an allowlist regex, quote all expansions, and use arrays instead of space-joined strings.

### Weakening guest authentication while exposing RDP publicly
```bat
:: BAD: oem/install.bat:3-5 disables NLA and opens TCP 3389 broadly,
:: while compose.yml:25 publishes 3389 on all interfaces and the workflow
:: starts a bore.pub public RDP relay.
reg add "HKLM\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp" /v UserAuthentication /t REG_DWORD /d 0 /f
netsh advfirewall firewall add rule name="RDP-TCP-3389" dir=in action=allow protocol=tcp localport=3389 enable=yes
```
Default to Tailscale-only access, keep NLA enabled, and make public tunnels explicit opt-in.
