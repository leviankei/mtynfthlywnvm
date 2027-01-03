# Dependencies, Binaries & Secrets

## Rules
- Essential CLI dependencies are `gh` (release create/upload/download/list/delete, `repo view --json isPrivate`, `workflow run`), `docker` / `docker compose`, `curl`, `zstd`, `tar --sparse`, `tailscale` / `tailscaled`, `sha256sum`, `split`, plus GNU coreutils, `udevadm`, `mknod`, and `apt-get`.
- Version-pin optional public-tunnel binaries and gate them behind `${#WIN_PASSWORD} -ge 12` with `continue-on-error: true`: `bore v0.6.0`, `caddy v2.8.4`, `cloudflared 2024.12.2`.
- Reference secrets **by name only**; never hardcode or log values. Secret names: `WIN_PASSWORD`, `WIN_USERNAME` (hardcoded `Matin` in the workflow), `TS_AUTH_KEY` (Reusable + Ephemeral), `BACKUP_TOKEN` (mapped to `GH_TOKEN`), `BACKUP_REPO` (private), `CF_TUNNEL_TOKEN` (README-only, unimplemented).
- Workflow inputs are `restore_tag`, `disk_size`, `backup_minutes`; internal tunables are `PART_SIZE`, `INCLUDE_ISO`, `FORCE`, `STORAGE_DIR`, `SHARED_DIR`, `WIN_VERSION`, `RAM_SIZE`, `CPU_CORES`, `JOB_START`, `TAG`, `WORK`, `BACKUP_MINUTES`, `RESTORE_TAG`.
- Only `actions/checkout@v4` is used as a marketplace action; self-dispatch uses `gh workflow run` with `github.token` (not `BACKUP_TOKEN`).

## Examples

### Secret indirection and env contract (`scripts/common.sh:18-24`, `.github/workflows/windows11-desktop.yml:58-65`)
```bash
need_backup_env() {
  : "${BACKUP_REPO:?Codespaces secret BACKUP_REPO is missing}"
  : "${BACKUP_TOKEN:?Codespaces secret BACKUP_TOKEN is missing}"
  export BACKUP_REPO
  export GH_TOKEN="$BACKUP_TOKEN"
  command -v zstd >/dev/null || sudo apt-get install -y zstd
}
```
```yaml
      WIN_USERNAME: Matin
      WIN_PASSWORD: ${{ secrets.WIN_PASSWORD }}
      BACKUP_REPO: ${{ secrets.BACKUP_REPO }}
      TS_AUTH_KEY: ${{ secrets.TS_AUTH_KEY }}
      GH_TOKEN: ${{ secrets.BACKUP_TOKEN }}
      GODEBUG: http2client=0
```

### Version-pinned tunnel binaries behind the password gate (`.github/workflows/windows11-desktop.yml:239-250`, `266-279`)
```bash
if [ "${#WIN_PASSWORD}" -lt 12 ]; then
  echo "Tunnel NOT started: WIN_PASSWORD must be at least 12 characters"
  exit 0
fi
URL="https://github.com/ekzhang/bore/releases/download/v0.6.0/bore-v0.6.0-x86_64-unknown-linux-musl.tar.gz"
if ! curl -fsSL --retry 5 "$URL" | tar xz -C /tmp; then
  echo "Could not download bore, skipping the tunnel"
  exit 0
fi
```
```bash
CADDY="https://github.com/caddyserver/caddy/releases/download/v2.8.4/caddy_2.8.4_linux_amd64.tar.gz"
CF="https://github.com/cloudflare/cloudflared/releases/download/2024.12.2/cloudflared-linux-amd64"
if ! curl -fsSL --retry 5 "$CADDY" | tar xz -C /tmp caddy || ! curl -fsSL --retry 5 -o /tmp/cloudflared "$CF"; then
  echo "Download failed, skipping the noVNC link"
  exit 0
fi
```

### Self-dispatch with the workflow token (`.github/workflows/windows11-desktop.yml:371-375`)
```yaml
      - name: Start the next run
        if: ${{ !cancelled() && steps.backup.outputs.attempted == 'true' }}
        env:
          GH_TOKEN: ${{ github.token }}
        run: gh workflow run "$GITHUB_WORKFLOW" -R "$GITHUB_REPOSITORY"
```

## Anti-patterns

### Unpinned third-party code execution
```bash
# BAD: scripts/tailscale.sh:3 and .github/workflows/windows11-desktop.yml:202
curl -fsSL https://tailscale.com/install.sh | sh
# BAD: compose.yml:3 — dockurr/windows has no digest or tag pin
image: dockurr/windows
```
Prefer pinned versions or digests and verify checksums; `bore`/`caddy`/`cloudflared` are version-pinned but still lack checksum verification.

### Documenting dependencies that do not exist in code
```markdown
# BAD: README.md:18-22, 32 — RustDesk 1.5.5 and CF_TUNNEL_TOKEN are documented
# but oem/install.bat never installs RustDesk and no workflow step reads CF_TUNNEL_TOKEN.
```
Keep `README.md` aligned with `compose.yml`, `oem/install.bat`, and the workflow; also note `README.md` omits the required `BACKUP_REPO` secret and says backups live on "this repo" instead of the private `BACKUP_REPO`.
