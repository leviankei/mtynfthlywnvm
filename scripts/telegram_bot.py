#!/usr/bin/env python3
"""Telegram bot for win11-codespace - notifications for GitHub Actions workflow.

Provides status notifications for:
- Workflow start/stop events
- Backup success/failure
- VM health checks
- Retention policy status
- Daily summaries
- Severity-based alert filtering

Uses environment variables for secrets (no hardcoded credentials).
Messages formatted in Markdown v2 for rich formatting with auto-escaping.
"""

import os
import sys
import asyncio
import logging
import json
from datetime import datetime, timedelta

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("telegram-bot")

# Read configuration from environment variables
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

if not TELEGRAM_BOT_TOKEN:
    logger.error("TELEGRAM_BOT_TOKEN environment variable is required")
    sys.exit(1)

if not TELEGRAM_CHAT_ID:
    logger.error("TELEGRAM_CHAT_ID environment variable is required")
    sys.exit(1)

# Project context constants
BACKUP_MINUTES_DEFAULT = 310  # Default backup begins at minute 310 of job
MAX_JOB_MINUTES = 360  # 6-hour job cap
RELEASE_TAG_PREFIX = "win-"
RELEASE_TAG_FORMAT = "%Y%m%d-%H%M%S"

# Severity levels for alert filtering
SEVERITY_LEVELS = {"critical": 0, "high": 1, "medium": 2, "low": 3}
REQUIRED_SEVERITY = int(os.getenv("TELEGRAM_SEVERITY", "0"))  # Default: show all

# Daily summary tracking
DAILY_SUMMARY_FILE = os.getenv(
    "TELEGRAM_DAILY_SUMMARY_PATH", "/tmp/telegram_daily_summary.json"
)


def escape_markdown_v2(text: str) -> str:
    """Escape Markdown v2 special characters."""
    escape_chars = r"_*`[]()>#+-=|{}.!"
    for char in escape_chars:
        text = text.replace(char, f"\\{char}")
    return text


async def _send_telegram_message(message: str) -> None:
    """Send a message to Telegram chat via the Bot API."""
    import aiohttp

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "MarkdownV2",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload) as resp:
                if resp.status != 200:
                    t = await resp.text()
                    logger.error(f"Telegram API error {resp.status}: {t}")
                else:
                    logger.info("Message sent to Telegram successfully")
    except ImportError:
        logger.error("aiohttp is required: pip install aiohttp")
        raise
    except Exception as e:
        logger.error(f"Failed to send Telegram message: {e}")
        raise


def _check_severity(severity: str) -> bool:
    """Check if message should be sent based on severity level."""
    if severity.lower() == "none":
        return True  # Always send
    if severity.lower() == "all":
        return True
    if not severity:
        return True  # Default: send everything

    level = SEVERITY_LEVELS.get(severity.lower(), 99)
    return level <= REQUIRED_SEVERITY


def _update_daily_summary(
    event: str, severity: str = "medium", extra_data: dict = None
) -> None:
    """Update daily summary tracking file."""
    try:
        # Read existing summary
        if os.path.exists(DAILY_SUMMARY_FILE):
            with open(DAILY_SUMMARY_FILE, "r", encoding="utf-8") as f:
                summary = json.load(f)
        else:
            summary = {
                "date": datetime.utcnow().strftime("%Y-%m-%d"),
                "events": {},
            }

        # Update event count
        if event not in summary["events"]:
            summary["events"][event] = 0
        summary["events"][event] += 1

        # Write back
        summary["date"] = datetime.utcnow().strftime("%Y-%m-%d")
        with open(DAILY_SUMMARY_FILE, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.debug(f"Failed to update daily summary: {e}")


async def notify_workflow_start(
    workflow_run_id: int,
    event: str,
    ref: str,
    severity: str = "high",
) -> None:
    """Notify that a GitHub Actions workflow has started."""
    if not _check_severity(severity):
        logger.info(f"Suppressed workflow start notification (severity: {severity})")
        return

    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    title = "🚀 **Workflow Start**"
    message = f"""{title}

*Workflow Run ID:* `{workflow_run_id}`
*Triggered by:* `{event}`
*Ref:* `{ref}`
*Time:* {timestamp}

The win11-codespace VM is starting up...
Backup will begin in {BACKUP_MINUTES_DEFAULT} minutes.
Maximum job duration: {MAX_JOB_MINUTES // 60} hours."""

    await _send_telegram_message(escape_markdown_v2(message))
    _update_daily_summary(f"workflow_start:{severity}", severity)


async def notify_backup_success(
    release_tag: str,
    backup_minutes: int,
    elapsed: float,
    severity: str = "low",
) -> None:
    """Notify that a backup completed successfully."""
    if not _check_severity(severity):
        logger.info(f"Suppressed backup success notification (severity: {severity})")
        return

    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    title = "✅ **Backup Success**"

    # Validate release tag format
    tag_name = release_tag or "unknown"
    if not release_tag.startswith(RELEASE_TAG_PREFIX):
        logger.warning(f"Release tag '{release_tag}' doesn't match expected format {RELEASE_TAG_PREFIX}*")

    message = f"""{title}

*Release Tag:* `{tag_name}`
*Backup started at:* minute {backup_minutes} of job
*Elapsed time:* {elapsed:.1f} seconds
*Status:* Backup completed and verified
*Retention:* Newest complete backup kept

The Windows 11 VM snapshot is ready for restore."""

    await _send_telegram_message(escape_markdown_v2(message))
    _update_daily_summary(f"backup_success:{severity}", severity)


async def notify_backup_failed(
    backup_minutes: int,
    error: str,
    severity: str = "high",
) -> None:
    """Notify that a backup failed."""
    if not _check_severity(severity):
        logger.info(f"Suppressed backup failed notification (severity: {severity})")
        return

    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    title = "❌ **Backup Failed**"

    # Truncate error if too long (avoid flooding Telegram)
    error_summary = error[:100] + ("..." if len(error) > 100 else "")

    message = f"""{title}

*Backup scheduled at:* minute {backup_minutes} of job
*Error:* {escape_markdown_v2(error_summary)}
*Status:* Backup could not be completed
*Action:* Restoring from newest complete previous backup

Check the workflow logs for full error details."""

    await _send_telegram_message(escape_markdown_v2(message))
    _update_daily_summary(f"backup_failed:{severity}", severity)


async def notify_vm_health(
    vm_status: str,
    tailscale_status: str,
    disk_size: str,
    backup_remaining_mins: int,
    job_elapsed_mins: int,
    severity: str = "medium",
) -> None:
    """Notify VM health check status."""
    if not _check_severity(severity):
        logger.info(f"Suppressed VM health notification (severity: {severity})")
        return

    title = "🏥 **VM Health Check**"

    # Calculate time remaining in job
    job_remaining_mins = max(
        0, (MAX_JOB_MINUTES // 60) * 60 - job_elapsed_mins
    )

    # Auto-alert for Tailscale disconnection
    tailscale_alert = ""
    if tailscale_status.lower() == "disconnected" and job_elapsed_mins > 5:
        tailscale_alert = "\n🚨 *Tailscale Disconnected!* Check network connectivity."

    message = f"""{title}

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


async def notify_retention(
    status: str,
    tag1: str,
    tag2: str,
    severity: str = "low",
) -> None:
    """Notify about backup retention policy."""
    if not _check_severity(severity):
        logger.info(f"Suppressed retention notification (severity: {severity})")
        return

    title = "🗂️ **Retention Policy**"

    message = f"""{title}

*Status:* {escape_markdown_v2(status)}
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
    """Send daily summary of all Telegram notifications sent."""
    try:
        if os.path.exists(DAILY_SUMMARY_FILE):
            with open(DAILY_SUMMARY_FILE, "r", encoding="utf-8") as f:
                summary = json.load(f)
        else:
            # No summary data for today
            message = "📊 **Daily Summary**\n\nNo notification data for today."
            await _send_telegram_message(escape_markdown_v2(message))
            return

        title = "📊 **Daily Summary**"
        text = f"""{title}

*Date:* {summary.get("date", "unknown")}
*Total Events:* {sum(summary.get("events", {}).values())}

*Event Breakdown:*
"""

        events = summary.get("events", {})
        for event, count in sorted(events.items(), key=lambda x: -x[1]):
            text += f"- `{event}`: {count}\n"

        # Add context about the project
        text += f"""

*win11-codespace Context:*
- Backup interval: every {BACKUP_MINUTES_DEFAULT} minutes
- Max job duration: {MAX_JOB_MINUTES // 60} hours
- Retention: keeps newest 2 complete backups
- Severity filtering: active (level {REQUIRED_SEVERITY})"""

        message = text
        await _send_telegram_message(escape_markdown_v2(message))
    except Exception as e:
        logger.error(f"Failed to send daily summary: {e}")


async def main() -> None:
    """Main entry point for the Telegram bot."""
    if len(sys.argv) < 2:
        print("Usage: python telegram_bot.py <command>")
        print("Available commands: ping, workflow_start, backup_success, backup_failed, vm_health, retention, daily_summary")
        sys.exit(1)

    command = sys.argv[1].lower()

    # Parse severity from environment or default
    global REQUIRED_SEVERITY
    REQUIRED_SEVERITY = int(os.getenv("TELEGRAM_SEVERITY", "0"))

    try:
        if command == "ping":
            message = "🏓 **Pong!**\nThe Telegram bot is working correctly."
            await _send_telegram_message(escape_markdown_v2(message))
            print("Ping sent to Telegram")

        elif command == "workflow_start":
            if len(sys.argv) < 5:
                print(
                    "Usage: python telegram_bot.py workflow_start <workflow_run_id> <event> <ref> [severity]"
                )
                sys.exit(1)
            workflow_run_id = int(sys.argv[2])
            event = sys.argv[3]
            ref = sys.argv[4]
            severity = sys.argv[5] if len(sys.argv) > 5 else "high"
            await notify_workflow_start(workflow_run_id, event, ref, severity)

        elif command == "backup_success":
            if len(sys.argv) < 6:
                print(
                    "Usage: python telegram_bot.py backup_success <release_tag> <backup_minutes> <elapsed> [severity]"
                )
                sys.exit(1)
            release_tag = sys.argv[2]
            backup_minutes = int(sys.argv[3])
            elapsed = float(sys.argv[4])
            severity = sys.argv[5] if len(sys.argv) > 5 else "low"
            await notify_backup_success(release_tag, backup_minutes, elapsed, severity)

        elif command == "backup_failed":
            if len(sys.argv) < 5:
                print(
                    "Usage: python telegram_bot.py backup_failed <backup_minutes> <error> [severity]"
                )
                sys.exit(1)
            backup_minutes = int(sys.argv[1]) if len(sys.argv) > 1 else int(sys.argv[0])
            error = sys.argv[1] if len(sys.argv) > 1 else "unknown"
            severity = sys.argv[2] if len(sys.argv) > 2 else "high"
            await notify_backup_failed(backup_minutes, error, severity)

        elif command == "vm_health":
            if len(sys.argv) < 7:
                print(
                    "Usage: python telegram_bot.py vm_health <vm_status> <tailscale_status> <disk_size> <backup_remaining_mins> <job_elapsed_mins> [severity]"
                )
                sys.exit(1)
            vm_status = sys.argv[2]
            tailscale_status = sys.argv[3]
            disk_size = sys.argv[4]
            backup_remaining_mins = int(sys.argv[5])
            job_elapsed_mins = int(sys.argv[6])
            severity = sys.argv[7] if len(sys.argv) > 7 else "medium"
            await notify_vm_health(
                vm_status, tailscale_status, disk_size, backup_remaining_mins, job_elapsed_mins, severity
            )

        elif command == "retention":
            if len(sys.argv) < 5:
                print(
                    "Usage: python telegram_bot.py retention <status> <tag1> <tag2> [severity]"
                )
                sys.exit(1)
            status = sys.argv[2]
            tag1 = sys.argv[1]
            tag2 = sys.argv[2] if len(sys.argv) > 2 else ""
            severity = sys.argv[3] if len(sys.argv) > 3 else "low"
            await notify_retention(status, tag1, tag2, severity)

        elif command == "daily_summary":
            await notify_daily_summary()

        else:
            print(f"Unknown command: {command}")
            print("Available commands: ping, workflow_start, backup_success, backup_failed, vm_health, retention, daily_summary")
            sys.exit(1)

    except Exception as e:
        logger.error(f"Error executing command '{command}': {e}")
        print(f"Error: {e}")
        # Try to send error to Telegram if possible
        try:
            if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
                await _send_telegram_message(
                    escape_markdown_v2(f"❌ *Bot Error*\n`{str(e)[:200]}`")
                )
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())