#!/usr/bin/env bash
set -euo pipefail
command -v tailscale >/dev/null 2>&1 || { curl -fsSL https://tailscale.com/install.sh -o /tmp/ts-install.sh; echo "361bef21cb4bd5d6a5d09d00863231dec9da07a0d17a8cd9f39bc55e62628558  /tmp/ts-install.sh" | sha256sum -c -; sh /tmp/ts-install.sh; }
if [ ! -c /dev/net/tun ]; then
  sudo mkdir -p /dev/net
  sudo mknod /dev/net/tun c 10 200
  sudo chmod 666 /dev/net/tun
fi
if ! pgrep -x tailscaled >/dev/null; then
  sudo mkdir -p /var/lib/tailscale
  sudo nohup tailscaled --state=/var/lib/tailscale/tailscaled.state >/tmp/tailscaled.log 2>&1 < /dev/null &
  sleep 3
fi

auth_file=""
cleanup() {
  if [ -n "$auth_file" ]; then rm -f -- "$auth_file"; fi
}
trap cleanup EXIT

if [ -n "${TS_AUTH_KEY:-}" ]; then
  auth_file="$(mktemp)"
  chmod 600 "$auth_file"
  printf '%s\n' "$TS_AUTH_KEY" > "$auth_file"
  sudo tailscale up --hostname=win11-codespace --accept-dns=false --accept-routes=false --auth-key=file:"$auth_file"
  rm -f -- "$auth_file"
  auth_file=""
else
  sudo tailscale up --hostname=win11-codespace --accept-dns=false --accept-routes=false
fi

tailscale ip -4
sudo tailscale serve --bg --tcp=3389 tcp://127.0.0.1:3389
