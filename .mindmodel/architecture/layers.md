# Architecture Layers & Call Graph

## Rules
- Model four layers: **host/runner** (KVM, tun, disk cleanup, CLI tools) → **container `windows`** (Compose, noVNC 8006, RDP 3389) → **guest Windows 11 Pro** (OEM setup, power config, RDP) → **private `BACKUP_REPO`** (Releases, `win-*` tags, `SHA256SUMS`).
- Prepare the host before starting the container: KVM udev rule first, `/dev/net/tun` second, `zstd`/`curl` third, disk cleanup first.
- Shut the guest down cleanly before any full snapshot (`stop -t 120` in scripts, `stop -t 240` + `sync` in the workflow); never snapshot a running disk.
- Keep `SHA256SUMS` as the single source of truth for part names and integrity; upload it last as the completion marker.
- Preserve the inter-script graph: `common.sh` is sourced by `start.sh:2`, `stop.sh:2`, `backup.sh:2`, `restore.sh:2`; `backup.sh:33` invokes `upload_part.sh` via `split --filter`; `restore.sh:41` calls `start.sh` in full mode; `.devcontainer/devcontainer.json:25` calls `start.sh`; `tailscale.sh` is standalone.
- Remember the boundary: `.github/workflows/windows11-desktop.yml` calls **none** of `scripts/*.sh` — it reimplements the same stages inline.

## Examples

### Host preparation before container start (`.github/workflows/windows11-desktop.yml:80-99`)
```bash
echo 'KERNEL=="kvm", GROUP="kvm", MODE="0666", OPTIONS+="static_node=kvm"' | sudo tee /etc/udev/rules.d/99-kvm4all.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --name-match=kvm
ls -l /dev/kvm
sudo mkdir -p /dev/net
[ -c /dev/net/tun ] || sudo mknod /dev/net/tun c 10 200
sudo chmod 666 /dev/net/tun
```
```bash
sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL /usr/local/share/boost "$AGENT_TOOLSDIRECTORY" || true
sudo docker image prune -af || true
sudo apt-get update -qq
sudo apt-get install -y -qq zstd curl
```

### Script layering via `common.sh` (`scripts/common.sh:3-11`, `scripts/start.sh:2-7`)
```bash
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT
export STORAGE_DIR="${STORAGE_DIR:-$ROOT/storage}"
export SHARED_DIR="${SHARED_DIR:-$ROOT/shared}"
mkdir -p "$STORAGE_DIR" "$SHARED_DIR"
COMPOSE=(docker compose -f "$ROOT/compose.yml")
```
```bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need_win_env

[ -c /dev/kvm ] || die "/dev/kvm not found, Windows would be extremely slow"
sudo chmod 666 /dev/kvm
```

### Streaming backup layer crossing into the release layer (`scripts/backup.sh:30-35`, `scripts/upload_part.sh:3-12`)
```bash
cd "$src"
tar --sparse "${excl[@]}" -cpf - . \
  | zstd -T0 -3 \
  | split -b "${PART_SIZE:-1900M}" -d -a 3 --filter='bash "$ROOT/scripts/upload_part.sh"' - "$prefix.tar.zst.part"

gh release upload "$TAG" "$WORK/SHA256SUMS" -R "$BACKUP_REPO" --clobber
```
```bash
name="$(basename "$FILE")"
part="$WORK/$name"
cat > "$part"
( cd "$WORK" && sha256sum "$name" >> SHA256SUMS )
for i in 1 2 3 4 5; do
  if gh release upload "$TAG" "$part" -R "$BACKUP_REPO" --clobber; then break; fi
  [ "$i" = 5 ] && { echo "upload failed: $name" >&2; exit 1; }
  sleep 15
done
```

## Anti-patterns

### Mixing archive layouts across the two implementations
```bash
# BAD: scripts/backup.sh:30-33 archives '.' from $STORAGE_DIR (no shared/),
# while .github/workflows/windows11-desktop.yml:325 archives 'storage shared'
# from the workspace root and extracts into '.' at line 135.
# Both produce win-YYYYMMDD-HHMMSS tags and win.tar.zst.partNNN names.
```
Define one versioned archive contract (root layout + manifest version) and check it before restore; otherwise a `win-*` tag written by one implementation can destroy or corrupt the other's disk.

### Deleting local state before extraction succeeds
```bash
# BAD: .github/workflows/windows11-desktop.yml:134-136
rm -rf storage shared
if ! ( cd "$w" && cat "${parts[@]}" ) | zstd -dc | tar --sparse -xpf - -C .; then
  return 1
fi
```
Extract into a staging directory and swap only after `sha256sum -c`, extraction, and the non-empty `storage` assertion all pass.
