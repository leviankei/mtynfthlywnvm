#!/usr/bin/env bash
set -euo pipefail

need_backup_env() {
	if [ "$BACKUP" = "1" ]; then
		if ! command -v zstd >/dev/null 2>&1; then
			die "zstd is required but not installed (workflow/devcontainer must provide it); INCLUDE_ISO=1 skips sparse check"
		fi
		# ... backup logic
	fi
}

export GH_TOKEN="$BACKUP_TOKEN"
validate_disk_size