#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

if [ "${PUBLIC_TUNNELS:-0}" != 1 ]; then
  log "Public tunnels disabled (set PUBLIC_TUNNELS=1 to enable)"
  exit 0
fi
if [ -z "${WIN_PASSWORD:-}" ] || [ "${#WIN_PASSWORD}" -lt 12 ]; then
  log "Public tunnels NOT started: WIN_PASSWORD must be at least 12 characters"
  exit 0
fi

ts_user="${WIN_USERNAME:-Matin}"
[[ "$ts_user" =~ ^[A-Za-z0-9_.-]+$ ]] || die "Invalid WIN_USERNAME for basic_auth"

DIR="${TUNNEL_DIR:-/tmp/win11-tunnels}"
mkdir -p "$DIR/bin"
chmod 700 "$DIR"

BORE_URL="https://github.com/ekzhang/bore/releases/download/v0.6.0/bore-v0.6.0-x86_64-unknown-linux-musl.tar.gz"
CADDY_URL="https://github.com/caddyserver/caddy/releases/download/v2.8.4/caddy_2.8.4_linux_amd64.tar.gz"
CF_URL="https://github.com/cloudflare/cloudflared/releases/download/2024.12.2/cloudflared-linux-amd64"

BORE_SHA256="e484d1e3acba77169b773f31a5bfb34192d4b660f44a094a658a2522cd2270f7"
CADDY_SHA256="a7e8306c54138cf88e371c5ec0caf7baf142ecc1d60a30897dfb67d65d3748c8"
CF_SHA256="5237675a5e806120729acc78c5be02f9db5f406717699587abfa72b49b39fe40"

fetch_verified() {
  local url="$1" sha="$2" dest="$3"
  curl -fsSL --retry 5 -o "$dest" "$url" || die "Download failed: $url"
  if ! ( cd "$(dirname "$dest")" && printf '%s  %s\n' "$sha" "$(basename "$dest")" | sha256sum -c - ); then
    rm -f -- "$dest"
    die "SHA256 verification failed for $(basename "$dest")"
  fi
}

fetch_verified "$BORE_URL" "$BORE_SHA256" "$DIR/bore.tar.gz"
fetch_verified "$CADDY_URL" "$CADDY_SHA256" "$DIR/caddy.tar.gz"
fetch_verified "$CF_URL" "$CF_SHA256" "$DIR/cloudflared.bin"

rm -rf -- "$DIR/bin"
mkdir -p "$DIR/bin"
tar -xzf "$DIR/bore.tar.gz" -C "$DIR/bin" || die "Failed to extract bore"
tar -xzf "$DIR/caddy.tar.gz" -C "$DIR/bin" caddy || die "Failed to extract caddy"
mv "$DIR/cloudflared.bin" "$DIR/bin/cloudflared"
chmod 700 "$DIR/bin/bore" "$DIR/bin/caddy" "$DIR/bin/cloudflared"
rm -f -- "$DIR/bore.tar.gz" "$DIR/caddy.tar.gz"

if [ "${PUBLIC_RDP:-0}" = 1 ]; then
  log "Starting bore RDP relay"
  nohup "$DIR/bin/bore" local 3389 --to bore.pub > "$DIR/bore.log" 2>&1 < /dev/null &
  echo $! > "$DIR/bore.pid"
  bore_addr=""
  for _ in $(seq 1 30); do
    bore_addr="$(grep -m1 -oE 'bore\.pub:[0-9]+' "$DIR/bore.log" 2>/dev/null || true)"
    if [ -n "$bore_addr" ]; then break; fi
    sleep 1
  done
  if [ -z "$bore_addr" ]; then
    log "WARNING: bore RDP tunnel did not report an address"
  elif [ "${LOG_PUBLIC_ENDPOINTS:-0}" = 1 ]; then
    log "RDP endpoint: $bore_addr"
  fi
fi

HASH="$(printf '%s\n' "$WIN_PASSWORD" | "$DIR/bin/caddy" hash-password)" || die "Failed to hash WIN_PASSWORD"
( umask 077; printf '{\n  admin off\n  auto_https off\n}\nhttp://127.0.0.1:8007 {\n  bind 127.0.0.1\n  basic_auth {\n    %s %s\n  }\n  reverse_proxy 127.0.0.1:8006\n}\n' "$ts_user" "$HASH" > "$DIR/Caddyfile" )
unset HASH

nohup "$DIR/bin/caddy" run --config "$DIR/Caddyfile" --adapter caddyfile > "$DIR/caddy.log" 2>&1 < /dev/null &
echo $! > "$DIR/caddy.pid"

code=""
for _ in $(seq 1 20); do
  code="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8007/ 2>/dev/null || true)"
  if [ "$code" = "401" ]; then break; fi
  sleep 1
done
if [ "$code" != "401" ]; then
  kill "$(cat "$DIR/caddy.pid")" 2>/dev/null || true
  die "Caddy did not require authentication (expected HTTP 401, got ${code:-none}); cloudflared NOT started"
fi

nohup "$DIR/bin/cloudflared" tunnel --no-autoupdate --url http://127.0.0.1:8007 > "$DIR/cf.log" 2>&1 < /dev/null &
echo $! > "$DIR/cf.pid"

url=""
for _ in $(seq 1 30); do
  url="$(grep -m1 -oE 'https://[a-z0-9]+(-[a-z0-9]+)+\.trycloudflare\.com' "$DIR/cf.log" 2>/dev/null || true)"
  if [ -n "$url" ]; then break; fi
  sleep 2
done

if [ -n "$url" ]; then
  ( umask 077; printf '%s\n' "$url" > "$DIR/noVNC.url" )
  if [ "${LOG_PUBLIC_ENDPOINTS:-0}" = 1 ]; then
    log "noVNC endpoint: $url"
  else
    log "Public noVNC tunnel is up (endpoint hidden; set LOG_PUBLIC_ENDPOINTS=1 to print it)"
  fi
else
  log "WARNING: cloudflared did not report a tunnel URL within timeout"
fi
