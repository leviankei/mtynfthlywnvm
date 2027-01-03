# Verification & Smoke Checks

## Rules
- There is **no unit test framework**; verification is operational smoke checks against the runner, container, and guest.
- Probe runner hardware before Windows work with `.github/workflows/probe-runner.yml` (`nproc`, `free -g`, `df -h /`, `/dev/kvm`, tool versions, disk cleanup).
- Check noVNC readiness with `curl -fsS -o /dev/null http://127.0.0.1:8006/` (60 attempts: `2s` in `scripts/start.sh:30-36`, `10s` in the workflow at `192-195`).
- Do **not** use a plain TCP port check for Windows readiness: Docker publishes 3389 even during installation. Send the 19-byte RDP negotiation request and assert the first response byte is `03` (`.github/workflows/windows11-desktop.yml:216-237`, 225 × 20 s ≈ 75 min).
- Verify the Caddy auth gate returns HTTP `401` before publishing a cloudflared URL (`.github/workflows/windows11-desktop.yml:284-288`).
- Assert a non-empty `storage/` after restore (`.github/workflows/windows11-desktop.yml:138`) and verify every part with `sha256sum -c` before extraction.

## Examples

### Runner hardware probe (`.github/workflows/probe-runner.yml:14-43`)
```bash
echo "== CPU / RAM =="
nproc
free -g
echo "== DISK BEFORE =="
df -h /
echo "== KVM =="
ls -l /dev/kvm || echo "NO /dev/kvm"
```
```bash
docker --version
qemu-system-x86_64 --version 2>/dev/null || echo "qemu not installed (will apt-get install in the real job)"
zstd --version 2>/dev/null || echo "zstd missing"
gh --version 2>/dev/null || echo "gh missing"
```

### Real RDP handshake probe (`.github/workflows/windows11-desktop.yml:220-235`)
```bash
# Port 3389 is published by Docker and accepts connections even while
# Windows is still installing, so a plain port check is meaningless.
probe() {
  timeout 5 bash -c '
    exec 3<>/dev/tcp/127.0.0.1/3389 || exit 1
    printf "\x03\x00\x00\x13\x0e\xe0\x00\x00\x00\x00\x00\x01\x00\x08\x00\x03\x00\x00\x00" >&3
    n=$(head -c 4 <&3 | od -An -tx1 | tr -d " \n")
    [ "${n:0:2}" = "03" ]
  ' 2>/dev/null
}
for i in $(seq 1 225); do
  if probe; then echo "RDP answers after about $((i*20/60)) min"; exit 0; fi
  sleep 20
done
```

### Caddy 401 proof before tunnel publication (`.github/workflows/windows11-desktop.yml:282-289`)
```bash
nohup /tmp/caddy run --config /tmp/Caddyfile --adapter caddyfile > /tmp/caddy.log 2>&1 &
sleep 3
if [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8007/)" != "401" ]; then
  echo "Password page is not working, link NOT published"
  cat /tmp/caddy.log
  exit 0
fi
nohup /tmp/cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8007 > /tmp/cf.log 2>&1 &
```

## Anti-patterns

### Treating an open port as a healthy Windows guest
```bash
# BAD: Docker publishes 3389 immediately, so `nc -z 127.0.0.1 3389` succeeds
# while Windows is still installing. Use the 19-byte negotiation probe above.
nc -z 127.0.0.1 3389 && echo "Windows ready"
```

### Publishing an unauthenticated viewer on all interfaces
```bash
# BAD: .github/workflows/windows11-desktop.yml:183 rewrites the localhost-only
# binding from compose.yml:24 to 8006:8006, exposing noVNC without Caddy auth
# on the Tailscale IP (bypassing the 8007 basic-auth gate).
sed -i 's/127\.0\.0\.1:8006:8006/8006:8006/' compose.yml
```
Keep 8006 bound to `127.0.0.1` and route external browser access through the Caddy 8007 auth proxy.
