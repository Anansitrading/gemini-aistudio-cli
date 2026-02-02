#!/usr/bin/env python3
"""
Cookie Refresh Daemon for Gemini CLI.

Runs in the background and periodically refreshes authentication cookies
to keep the CLI active without manual re-authentication.

Usage:
    gemini-cli-refresh start    # Start the daemon
    gemini-cli-refresh stop     # Stop the daemon
    gemini-cli-refresh status   # Check daemon status
    gemini-cli-refresh once     # Run one refresh cycle
"""

import argparse
import atexit
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from .auth import (
    CONFIG_DIR,
    AUTH_FILE,
    headless_refresh,
    load_auth,
    CHROME_PROFILE,
)

DAEMON_PID_FILE = CONFIG_DIR / "refresh_daemon.pid"
DAEMON_LOG_FILE = CONFIG_DIR / "refresh_daemon.log"

# Refresh interval in seconds (default: 4 hours)
DEFAULT_REFRESH_INTERVAL = 4 * 60 * 60


def log(message: str):
    """Log a message with timestamp."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] {message}"
    print(log_line)

    # Also append to log file
    try:
        with open(DAEMON_LOG_FILE, "a") as f:
            f.write(log_line + "\n")
    except Exception:
        pass


def is_daemon_running() -> tuple[bool, int | None]:
    """Check if daemon is already running."""
    if not DAEMON_PID_FILE.exists():
        return False, None

    try:
        pid = int(DAEMON_PID_FILE.read_text().strip())
        # Check if process exists
        os.kill(pid, 0)
        return True, pid
    except (ValueError, ProcessLookupError, PermissionError):
        # PID file exists but process is dead
        DAEMON_PID_FILE.unlink(missing_ok=True)
        return False, None


def write_pid_file():
    """Write current PID to file."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DAEMON_PID_FILE.write_text(str(os.getpid()))


def remove_pid_file():
    """Remove PID file on exit."""
    DAEMON_PID_FILE.unlink(missing_ok=True)


def daemonize():
    """Daemonize the current process (Unix double-fork)."""
    # First fork
    try:
        pid = os.fork()
        if pid > 0:
            # Parent exits
            sys.exit(0)
    except OSError as e:
        log(f"First fork failed: {e}")
        sys.exit(1)

    # Decouple from parent environment
    os.chdir("/")
    os.setsid()
    os.umask(0)

    # Second fork
    try:
        pid = os.fork()
        if pid > 0:
            sys.exit(0)
    except OSError as e:
        log(f"Second fork failed: {e}")
        sys.exit(1)

    # Redirect standard file descriptors
    sys.stdout.flush()
    sys.stderr.flush()

    with open("/dev/null", "r") as devnull:
        os.dup2(devnull.fileno(), sys.stdin.fileno())

    # Redirect stdout/stderr to log file
    log_fd = open(DAEMON_LOG_FILE, "a")
    os.dup2(log_fd.fileno(), sys.stdout.fileno())
    os.dup2(log_fd.fileno(), sys.stderr.fileno())


def should_refresh() -> bool:
    """Check if we should refresh based on auth age."""
    try:
        auth = load_auth()
        age_hours = (time.time() - auth.get("extracted_at", 0)) / 3600
        # Refresh if older than 4 hours
        return age_hours > 4
    except Exception:
        # No auth file or error reading it
        return False


def run_refresh_loop(interval: int):
    """Main daemon loop that periodically refreshes cookies."""
    log(f"Starting refresh daemon (interval: {interval}s)")

    # Register cleanup
    atexit.register(remove_pid_file)

    def signal_handler(signum, frame):
        log(f"Received signal {signum}, shutting down...")
        remove_pid_file()
        sys.exit(0)

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    while True:
        try:
            if should_refresh():
                log("Auth is stale, attempting refresh...")

                if not CHROME_PROFILE.exists():
                    log("Warning: No Chrome profile found. Cannot do headless refresh.")
                    log("Run 'gemini-cli auth' manually to create profile.")
                else:
                    if headless_refresh():
                        log("Successfully refreshed authentication")
                    else:
                        log("Failed to refresh. Manual auth may be required.")
            else:
                log("Auth is still fresh, skipping refresh")

        except Exception as e:
            log(f"Error during refresh check: {e}")

        # Sleep until next check
        time.sleep(interval)


def cmd_start(args):
    """Start the refresh daemon."""
    running, pid = is_daemon_running()
    if running:
        print(f"Daemon already running (PID: {pid})")
        return 1

    # Check prerequisites
    if not AUTH_FILE.exists():
        print("Error: Not authenticated. Run 'gemini-cli auth' first.")
        return 1

    if not CHROME_PROFILE.exists():
        print("Warning: No Chrome profile found.")
        print("Headless refresh requires an existing profile from 'gemini-cli auth'")

    interval = args.interval

    if args.foreground:
        # Run in foreground (useful for debugging)
        print(f"Starting refresh daemon in foreground (interval: {interval}s)")
        print("Press Ctrl+C to stop")
        write_pid_file()
        run_refresh_loop(interval)
    else:
        # Daemonize
        print(f"Starting refresh daemon (interval: {interval}s)...")
        daemonize()
        write_pid_file()
        run_refresh_loop(interval)

    return 0


def cmd_stop(args):
    """Stop the refresh daemon."""
    running, pid = is_daemon_running()

    if not running:
        print("Daemon is not running")
        return 0

    try:
        os.kill(pid, signal.SIGTERM)
        print(f"Stopped daemon (PID: {pid})")

        # Wait for process to die
        for _ in range(10):
            try:
                os.kill(pid, 0)
                time.sleep(0.5)
            except ProcessLookupError:
                break

        DAEMON_PID_FILE.unlink(missing_ok=True)
        return 0

    except Exception as e:
        print(f"Failed to stop daemon: {e}")
        return 1


def cmd_status(args):
    """Check daemon status."""
    running, pid = is_daemon_running()

    print("Refresh Daemon Status")
    print("=" * 40)

    if running:
        print(f"  Status: Running (PID: {pid})")
    else:
        print("  Status: Not running")

    print(f"  PID file: {DAEMON_PID_FILE}")
    print(f"  Log file: {DAEMON_LOG_FILE}")

    # Show recent log entries
    if DAEMON_LOG_FILE.exists():
        print("\nRecent log entries:")
        try:
            lines = DAEMON_LOG_FILE.read_text().strip().split("\n")
            for line in lines[-5:]:
                print(f"  {line}")
        except Exception:
            pass

    # Show auth status
    try:
        auth = load_auth()
        age_hours = (time.time() - auth.get("extracted_at", 0)) / 3600
        print(f"\nAuth age: {age_hours:.1f} hours")
    except Exception:
        print("\nAuth: Not configured")

    return 0


def cmd_once(args):
    """Run a single refresh cycle."""
    print("Running single refresh cycle...")

    if not AUTH_FILE.exists():
        print("Error: Not authenticated. Run 'gemini-cli auth' first.")
        return 1

    if not CHROME_PROFILE.exists():
        print("Error: No Chrome profile found.")
        print("Headless refresh requires an existing profile from 'gemini-cli auth'")
        return 1

    if headless_refresh():
        print("Successfully refreshed authentication")
        return 0
    else:
        print("Refresh failed")
        return 1


def cmd_logs(args):
    """Show daemon logs."""
    if not DAEMON_LOG_FILE.exists():
        print("No log file found")
        return 1

    lines = args.lines

    try:
        all_lines = DAEMON_LOG_FILE.read_text().strip().split("\n")
        for line in all_lines[-lines:]:
            print(line)
        return 0
    except Exception as e:
        print(f"Error reading logs: {e}")
        return 1


def main():
    """Main entry point for refresh daemon."""
    parser = argparse.ArgumentParser(
        prog="gemini-cli-refresh",
        description="Cookie refresh daemon for Gemini CLI",
    )

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # start command
    start_parser = subparsers.add_parser("start", help="Start the daemon")
    start_parser.add_argument(
        "--interval", "-i",
        type=int,
        default=DEFAULT_REFRESH_INTERVAL,
        help=f"Refresh interval in seconds (default: {DEFAULT_REFRESH_INTERVAL})"
    )
    start_parser.add_argument(
        "--foreground", "-f",
        action="store_true",
        help="Run in foreground instead of daemonizing"
    )
    start_parser.set_defaults(func=cmd_start)

    # stop command
    stop_parser = subparsers.add_parser("stop", help="Stop the daemon")
    stop_parser.set_defaults(func=cmd_stop)

    # status command
    status_parser = subparsers.add_parser("status", help="Check daemon status")
    status_parser.set_defaults(func=cmd_status)

    # once command
    once_parser = subparsers.add_parser("once", help="Run single refresh cycle")
    once_parser.set_defaults(func=cmd_once)

    # logs command
    logs_parser = subparsers.add_parser("logs", help="Show daemon logs")
    logs_parser.add_argument(
        "--lines", "-n",
        type=int,
        default=20,
        help="Number of lines to show (default: 20)"
    )
    logs_parser.set_defaults(func=cmd_logs)

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return 0

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
