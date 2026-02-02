#!/usr/bin/env python3
"""
Gemini CLI - Command-line interface for Google AI Studio video analysis.

Usage:
    gemini-cli auth              # Authenticate with Google AI Studio
    gemini-cli ask VIDEO PROMPT  # Analyze a video with a prompt
    gemini-cli upload VIDEO      # Upload a video file
    gemini-cli list              # List uploaded files
    gemini-cli delete FILE_ID    # Delete an uploaded file
    gemini-cli refresh           # Refresh authentication tokens
"""

import argparse
import sys
import subprocess
import os
from pathlib import Path

from . import __version__
from .auth import interactive_auth, headless_refresh, load_auth, AUTH_FILE
from .client import AIStudioClient, AuthenticationError, VIDEO_MIMETYPES
from .browser_client import BrowserClient


def cmd_start_chrome(args):
    """Start Chrome with remote debugging enabled."""
    port = args.port

    # Find Chrome
    chrome_paths = [
        "google-chrome",
        "google-chrome-stable",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]

    chrome_bin = None
    for path in chrome_paths:
        try:
            result = subprocess.run(["which", path], capture_output=True, text=True)
            if result.returncode == 0:
                chrome_bin = result.stdout.strip()
                break
        except:
            if os.path.exists(path):
                chrome_bin = path
                break

    if not chrome_bin:
        print("Error: Could not find Chrome/Chromium", file=sys.stderr)
        return 1

    print(f"Starting Chrome with remote debugging on port {port}...")
    print(f"Chrome: {chrome_bin}")
    print()
    print("IMPORTANT: Log into aistudio.google.com in this browser window")
    print("Then run your gemini-cli commands in another terminal.")
    print()

    cmd = [
        chrome_bin,
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
        "https://aistudio.google.com/prompts/new_chat",
    ]

    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"Chrome started. You can now use: gemini-cli ask <video> <prompt>")
        return 0
    except Exception as e:
        print(f"Error starting Chrome: {e}", file=sys.stderr)
        return 1


def cmd_auth(args):
    """Interactive authentication flow using browser automation."""
    print("Opening browser for Google AI Studio login...")
    print("A browser window will open. Please log in to your Google account.")
    print()

    try:
        # Use visible browser for authentication
        client = BrowserClient(headless=False)
        client.start()
        print()
        print("✓ Authentication successful!")
        print(f"  Profile saved to: {client.PROFILE_DIR}")
        print()
        print("You can now use: gemini-cli ask <video> <prompt>")
        client.close()
        return 0
    except Exception as e:
        print(f"Error during authentication: {e}", file=sys.stderr)
        return 1


def cmd_refresh(args):
    """Refresh authentication tokens."""
    if headless_refresh():
        print("Authentication refreshed successfully.")
        return 0
    else:
        print("Headless refresh failed. Running interactive auth...")
        interactive_auth()
        return 0


def cmd_status(args):
    """Show authentication status."""
    try:
        auth = load_auth()
        import time
        age_hours = (time.time() - auth.get("extracted_at", 0)) / 3600

        print("Authentication Status")
        print("=" * 40)
        print(f"  Auth file: {AUTH_FILE}")
        print(f"  Cookie count: {auth.get('cookie_count', 'unknown')}")
        print(f"  Age: {age_hours:.1f} hours")
        print(f"  SAPISID: {'present' if auth.get('sapisid') else 'missing'}")

        if age_hours > 6:
            print("\n⚠ Auth is getting stale. Consider running: gemini-cli refresh")

        return 0
    except RuntimeError as e:
        print(f"Not authenticated: {e}")
        print("Run: gemini-cli auth")
        return 1


def cmd_ask(args):
    """Analyze a video with a prompt using browser automation."""
    video_path = args.video
    prompt = args.prompt
    headless = not args.visible

    # Validate video file
    path = Path(video_path)
    if not path.exists():
        print(f"Error: File not found: {video_path}", file=sys.stderr)
        return 1

    ext = path.suffix.lower()
    if ext not in VIDEO_MIMETYPES:
        print(f"Warning: {ext} may not be a supported video format")
        print(f"Supported: {', '.join(VIDEO_MIMETYPES.keys())}")

    try:
        print(f"Video: {video_path}")
        print(f"Prompt: {prompt}")
        print("-" * 40)

        with BrowserClient(headless=headless) as client:
            response = client.analyze_video(str(path.absolute()), prompt)
            print(response)

        return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        if args.debug:
            import traceback
            traceback.print_exc()
        return 1


def cmd_upload(args):
    """Upload a video file."""
    video_path = args.video
    wait = args.wait

    path = Path(video_path)
    if not path.exists():
        print(f"Error: File not found: {video_path}", file=sys.stderr)
        return 1

    try:
        with AIStudioClient() as client:
            uploaded = client.upload_file(video_path)

            print(f"Uploaded: {uploaded.display_name}")
            print(f"  Name: {uploaded.name}")
            print(f"  URI: {uploaded.uri}")
            print(f"  Size: {uploaded.size_bytes / 1024 / 1024:.1f} MB")
            print(f"  State: {uploaded.state}")

            if wait and uploaded.is_processing:
                ready = client.wait_for_file_processing(uploaded)
                print(f"  Final state: {ready.state}")
                if ready.video_metadata:
                    print(f"  Duration: {ready.video_metadata.get('videoDuration', 'unknown')}")

            return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_list(args):
    """List uploaded files."""
    try:
        with AIStudioClient() as client:
            files = client.list_files()

            if not files:
                print("No files uploaded.")
                return 0

            print(f"{'Name':<40} {'State':<12} {'Size':<10} {'Type'}")
            print("-" * 80)

            for f in files:
                size_mb = f.size_bytes / 1024 / 1024
                short_name = f.name.split("/")[-1][:38]
                print(f"{short_name:<40} {f.state:<12} {size_mb:>6.1f} MB  {f.mime_type}")

            print(f"\nTotal: {len(files)} files")
            return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_delete(args):
    """Delete an uploaded file."""
    file_id = args.file_id

    if not args.yes:
        confirm = input(f"Delete file {file_id}? [y/N] ")
        if confirm.lower() != "y":
            print("Cancelled.")
            return 0

    try:
        with AIStudioClient() as client:
            if client.delete_file(file_id):
                print(f"Deleted: {file_id}")
                return 0
            else:
                print(f"Failed to delete: {file_id}")
                return 1

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_chat(args):
    """Interactive chat with optional video context."""
    model = args.model
    video_path = args.video

    try:
        with AIStudioClient() as client:
            file_uri = None

            # Upload video if provided
            if video_path:
                path = Path(video_path)
                if not path.exists():
                    print(f"Error: File not found: {video_path}", file=sys.stderr)
                    return 1

                uploaded = client.upload_file(video_path)
                ready = client.wait_for_file_processing(uploaded)
                file_uri = ready.uri
                print(f"Video loaded: {ready.display_name}")

            print(f"Model: {model}")
            print("Type 'exit' or Ctrl+C to quit")
            print("-" * 40)

            while True:
                try:
                    prompt = input("\nYou: ").strip()
                    if not prompt:
                        continue
                    if prompt.lower() in ("exit", "quit", "q"):
                        break

                    print("\nGemini: ", end="", flush=True)

                    for chunk in client.generate_stream(
                        prompt,
                        file_uri=file_uri,
                        model=model,
                    ):
                        print(chunk, end="", flush=True)
                    print()

                except KeyboardInterrupt:
                    print("\n")
                    break

            return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        prog="gemini-cli",
        description="Google AI Studio video analysis CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--debug", action="store_true", help="Enable debug output"
    )

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # auth command
    auth_parser = subparsers.add_parser(
        "auth", help="Authenticate with Google AI Studio"
    )
    auth_parser.set_defaults(func=cmd_auth)

    # refresh command
    refresh_parser = subparsers.add_parser(
        "refresh", help="Refresh authentication tokens"
    )
    refresh_parser.set_defaults(func=cmd_refresh)

    # status command
    status_parser = subparsers.add_parser(
        "status", help="Show authentication status"
    )
    status_parser.set_defaults(func=cmd_status)

    # ask command
    ask_parser = subparsers.add_parser(
        "ask", help="Analyze a video with a prompt (uses browser automation)"
    )
    ask_parser.add_argument("video", help="Path to video file")
    ask_parser.add_argument("prompt", help="Question or prompt about the video")
    ask_parser.add_argument(
        "--visible", action="store_true",
        help="Show browser window (default: headless)"
    )
    ask_parser.set_defaults(func=cmd_ask)

    # upload command
    upload_parser = subparsers.add_parser(
        "upload", help="Upload a video file"
    )
    upload_parser.add_argument("video", help="Path to video file")
    upload_parser.add_argument(
        "--wait", "-w", action="store_true",
        help="Wait for processing to complete"
    )
    upload_parser.set_defaults(func=cmd_upload)

    # list command
    list_parser = subparsers.add_parser(
        "list", help="List uploaded files"
    )
    list_parser.set_defaults(func=cmd_list)

    # delete command
    delete_parser = subparsers.add_parser(
        "delete", help="Delete an uploaded file"
    )
    delete_parser.add_argument("file_id", help="File ID or name to delete")
    delete_parser.add_argument(
        "--yes", "-y", action="store_true",
        help="Skip confirmation"
    )
    delete_parser.set_defaults(func=cmd_delete)

    # chat command
    chat_parser = subparsers.add_parser(
        "chat", help="Interactive chat with optional video"
    )
    chat_parser.add_argument(
        "--video", "-v",
        help="Optional video file to discuss"
    )
    chat_parser.add_argument(
        "--model", "-m",
        default="gemini-2.0-flash",
        help="Model to use (default: gemini-2.0-flash)"
    )
    chat_parser.set_defaults(func=cmd_chat)

    # start-chrome command
    chrome_parser = subparsers.add_parser(
        "start-chrome", help="Start Chrome with remote debugging for browser automation"
    )
    chrome_parser.add_argument(
        "--port", "-p", type=int, default=9222,
        help="Remote debugging port (default: 9222)"
    )
    chrome_parser.set_defaults(func=cmd_start_chrome)

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return 0

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
