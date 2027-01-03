#!/usr/bin/env python3
"""Telegram bot for win11-codespace - notifications for GitHub Actions workflow.

Uses environment variables for secrets (no hardcoded credentials).
Messages formatted in Markdown v2 with auto-escaping.
"""

import os
import sys
import asyncio
import logging
import json
from datetime import datetime

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("telegram-bot")

# Read configuration from environment variables
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# Project context constants
BACKUP_MINUTES_DEFAULT = 310  # Default backup begins at minute 310 of job
MAX_JOB_MINUTES = 360  # 6-hour job cap
RELEASE_TAG_PREFIX = "win-"

# Severity levels for alert filtering
SEVERITY_LEVELS = {"critical": 0, "high": 1, "medium": 2, "low": 3}
REQUIRED_SEVERITY = int(os.getenv("TELEGRAM_SEVERITY", "0"))  # Default: show all

# Daily summary tracking
DAILY_SUMMARY_FILE = os.getenv(
    "TELEGRAM_DAILY_SUMMARY_PATH", "/tmp/telegram_daily_summary.json"
)


def escape_markdown_v2(text: str) -> str:
    """Escape Markdown v2 special characters."""
    text = str(text)
    escape_chars = r"_*[]()~`>#+-=|{}.!"
    for char in escape_chars:
        text = text.replace(char, f"\\{char}")
    return text


async def _send_telegram_message(message: str) -> None:
    """Send a message to Telegram chat via the Bot API."""
    try:
        import aiohttp
    except ImportError:
        logger.warning("aiohttp is not installed; skipping Telegram notification")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "MarkdownV2",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    logger.error("Telegram API error %s: %s", resp.status, body)
                else:
                    logger.info("Message sent to Telegram successfully")
    except Exception as e:
        logger.error("Failed to send Telegram message: %s", e)


def _check_severity(severity: str) -> bool:
    """Check if message should be sent based on severity level."""
    if not severity:
        return True
    sev = severity.lower()
    if sev in ("none", "all"):
        return True
    level = SEVERITY_LEVELS.get(sev, 99)
    return level <= REQUIRED_SEVERITY


def _update_daily_summary(event: str, severity: str = "medium") -> None:
    """Update daily summary tracking file."""
    try:
        if os.path.exists(DAILY_SUMMARY_FILE):
            with open(DAILY_SUMMARY_FILE, "r", encoding="utf-8") as f:
                summary = json.load(f)
        else:
            summary = {"date": datetime.utcnow().strftime("%Y-%m-%d"), "events": {}}

        if event not in summary["events"]:
            summary["events"][event] = 0
        summary["events"][event] += 1
        summary["date"] = datetime.utcnow().strftime("%Y-%m-%d")
        with open(DAILY_SUMMARY_FILE, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.debug("Failed to update daily summary: %s", e)


def _require_telegram_config() -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID not set; skipping notification")
        return False
    return True


async def notify_workflow_start(workflow_run_id: int, event: str, ref: str, severity: str = "high") -> None:
    if not _check_severity(severity):
        logger.info("Suppressed workflow start notification (severity: %s)", severity)
        return
    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    message = f"""🚀 *Workflow Start*

*Workflow Run ID:* `{workflow_run_id}`
*Triggered by:* `{event}`
*Ref:* `{ref}`
*Time:* {timestamp}

The win11-codespace VM is starting up...
Backup will begin in {BACKUP_MINUTES_DEFAULT} minutes.
Maximum job duration: {MAX_JOB_MINUTES // 60} hours."""
    await _send_telegram_message(escape_markdown_v2(message))
    _update_daily_summary(f"workflow_start:{severity}", severity)


async def notify_backup_success(release_tag: str, backup_minutes: int, elapsed: float, severity: str = "low") -> None:
    if not _check_severity(severity):
        logger.info("Suppressed backup success notification (severity: %s)", severity)
        return
    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    tag_name = release_tag or "unknown"
    if tag_name != "unknown" and not tag_name.startswith(RELEASE_TAG_PREFIX):
        logger.warning("Release tag '%s' doesn't match expected format %s*", tag_name, RELEASE_TAG_PREFIX)
    message = f"""✅ *Backup Success*

*Release Tag:* `{tag_name}`
*Backup started at:* minute {backup_minutes} of job
*Elapsed time:* {elapsed:.1f} seconds
*Status:* Backup completed and verified
*Retention:* Newest complete backups kept
*Time:* {timestamp}

The Windows 11 VM snapshot is ready for restore."""
    await _send_telegram_message(escape_markdown_v2(message))
    _update_daily_summary(f"backup_success:{severity}", severity)


async def notify_backup_failed(backup_minutes: int, error: str, severity: str = "high") -> None:
    if not _check_severity(severity):
        logger.info("Suppressed backup failed notification (severity: %s)", severity)
        return
    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    error_summary = (error or "unknown")[:200]
    if error and len(error) > 200:
        error_summary += "..."
    message = f"""❌ *Backup Failed*

*Backup scheduled at:* minute {backup_minutes} of job
*Error:* {error_summary}
*Status:* Backup could not be completed
*Action:* Restoring from newest complete previous backup
*Time:* {timestamp}

Check the workflow logs for full error details."""
    await _send_telegram_message(escape_markdown_v2(message))
    _update_daily_summary(f"backup_failed:{severity}", severity)


async def notify_vm_health(vm_status: str, tailscale_status: str, disk_size: str, backup_remaining_mins: int, job_elapsed_mins: int, severity: str = "medium") -> None:
    if not _check_severity(severity):
        logger.info("Suppressed VM health notification (severity: %s)", severity)
        return
    job_remaining_mins = max(0, MAX_JOB_MINUTES - job_elapsed_mins)
    tailscale_alert = ""
    if str(tailscale_status).lower() == "disconnected" and job_elapsed_mins > 5:
        tailscale_alert = "\n🚨 *Tailscale Disconnected!* Check network connectivity."
    message = f"""🏥 *VM Health Check*

*VM Status:* `{vm_status}`
*Tailscale:* `{tailscale_status}`
*Disk Size:* `{disk_size}`
*Backup remaining:* {backup_remaining_mins} minutes
*Job elapsed:* {job_elapsed_mins} minutes
*Job remaining:* {job_remaining_mins} minutes

*Context:*
- Backup begins at minute {BACKUP_MINUTES_DEFAULT} of each job
- Maximum job duration: {MAX_JOB_MINUTES // 60} hours (360 minutes)
- Release tags format: {RELEASE_TAG_PREFIX}YYYYMMDD-HHMMSS{tailscale_alert}"""
    await _send_telegram_message(escape_markdown_v2(message))
    _update_daily_summary(f"vm_health:{severity}", severity)


async def notify_retention(status: str, tag1: str, tag2: str, severity: str = "low") -> None:
    if not _check_severity(severity):
        logger.info("Suppressed retention notification (severity: %s)", severity)
        return
    message = f"""🗂️ *Retention Policy*

*Status:* {status}
*Newest backup:* `{tag1 or "none"}`
*Second newest:* `{tag2 or "none"}`

*Policy:*
- Keeps newest 2 complete backups
- Backups older than 2 are cleaned up
- Backup interval: every {BACKUP_MINUTES_DEFAULT} minutes
- Maximum stored: 2 complete backups"""
    await _send_telegram_message(escape_markdown_v2(message))
    _update_daily_summary(f"retention:{severity}", severity)


async def notify_daily_summary() -> None:
    if os.path.exists(DAILY_SUMMARY_FILE):
        with open(DAILY_SUMMARY_FILE, "r", encoding="utf-8") as f:
            summary = json.load(f)
    else:
        summary = {"date": datetime.utcnow().strftime("%Y-%m-%d"), "events": {}}

    events = summary.get("events", {})
    total = sum(events.values())
    lines = [f"📊 *Daily Summary*", "", f"*Date:* {summary.get('date', 'unknown')}", f"*Total Events:* {total}", ""]
    if events:
        lines.append("*Event Breakdown:*")
        for event, count in sorted(events.items(), key=lambda x: -x[1]):
            lines.append(f"- `{event}`: {count}")
    else:
        lines.append("No notification data for today.")
    lines.extend(["", "*win11-codespace Context:*",
                  f"- Backup interval: every {BACKUP_MINUTES_DEFAULT} minutes",
                  f"- Max job duration: {MAX_JOB_MINUTES // 60} hours",
                  "- Retention: keeps newest 2 complete backups",
                  f"- Severity filtering: active (level {REQUIRED_SEVERITY})"])
    await _send_telegram_message(escape_markdown_v2("\n".join(lines)))


def _arg(i: int, default: str = "") -> str:
    return sys.argv[i] if len(sys.argv) > i else default


async def main() -> None:
    global REQUIRED_SEVERITY
    REQUIRED_SEVERITY = int(os.getenv("TELEGRAM_SEVERITY", "0"))

    if len(sys.argv) < 2:
        print("Usage: python telegram_bot.py <command> [args]")
        print("Commands: ping, workflow_start, backup_success, backup_failed, vm_health, retention, daily_summary")
        sys.exit(1)

    command = sys.argv[1].lower()

    if not _require_telegram_config():
        # Don't fail the workflow when Telegram is not configured.
        sys.exit(0)

    try:
        if command == "ping":
            await _send_telegram_message(escape_markdown_v2("🏓 *Pong!*\nThe Telegram bot is working correctly."))
            print("Ping sent to Telegram")

        elif command == "workflow_start":
            workflow_run_id = int(_arg(2, os.getenv("GITHUB_RUN_ID", "0")))
            event = _arg(3, os.getenv("GITHUB_EVENT_NAME", "unknown"))
            ref = _arg(4, os.getenv("GITHUB_REF", "unknown"))
            severity = _arg(5, os.getenv("severity", "high"))
            await notify_workflow_start(workflow_run_id, event, ref, severity)

        elif command == "backup_success":
            release_tag = _arg(2, os.getenv("release_tag", "unknown"))
            backup_minutes = int(_arg(3, os.getenv("backup_minutes", str(BACKUP_MINUTES_DEFAULT))))
            elapsed = float(_arg(4, os.getenv("elapsed", "0")))
            severity = _arg(5, os.getenv("severity", "low"))
            await notify_backup_success(release_tag, backup_minutes, elapsed, severity)

        elif command == "backup_failed":
            backup_minutes = int(_arg(2, os.getenv("backup_minutes", str(BACKUP_MINUTES_DEFAULT))))
            error = _arg(3, os.getenv("error", "unknown"))
            severity = _arg(4, os.getenv("severity", "high"))
            await notify_backup_failed(backup_minutes, error, severity)

        elif command == "vm_health":
            vm_status = _arg(2, os.getenv("vm_status", "unknown"))
            tailscale_status = _arg(3, os.getenv("tailscale_status", "unknown"))
            disk_size = _arg(4, os.getenv("disk_size", "unknown"))
            backup_remaining_mins = int(_arg(5, os.getenv("backup_remaining_mins", "0")))
            job_elapsed_mins = int(_arg(6, os.getenv("job_elapsed_mins", "0")))
            severity = _arg(7, os.getenv("severity", "medium"))
            await notify_vm_health(vm_status, tailscale_status, disk_size, backup_remaining_mins, job_elapsed_mins, severity)

        elif command == "retention":
            status = _arg(2, os.getenv("status", "unknown"))
            tag1 = _arg(3, os.getenv("tag1", ""))
            tag2 = _arg(4, os.getenv("tag2", ""))
            severity = _arg(5, os.getenv("severity", "low"))
            await notify_retention(status, tag1, tag2, severity)

        elif command == "daily_summary":
            await notify_daily_summary()

        else:
            print(f"Unknown command: {command}")
            print("Commands: ping, workflow_start, backup_success, backup_failed, vm_health, retention, daily_summary")
            sys.exit(1)

    except Exception as e:
        logger.error("Error executing command '%s': %s", command, e)
        # Never fail the workflow because a notification failed.
        sys.exit(0)


if __name__ == "__main__":
    asyncio.run(main())