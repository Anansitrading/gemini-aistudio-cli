"""
Authentication module for Google AI Studio.

Extracts cookies from Chrome using DevTools Protocol for
browser-level rate limits instead of API limits.
"""

import json
import subprocess
import time
import hashlib
import signal
import sys
from pathlib import Path
from typing import Optional
import requests

CONFIG_DIR = Path.home() / ".gemini-cli"
AUTH_FILE = CONFIG_DIR / "auth.json"
CHROME_PROFILE = CONFIG_DIR / "chrome-profile"
PID_FILE = CONFIG_DIR / "chrome.pid"

AISTUDIO_URL = "https://aistudio.google.com"
CDP_PORT = 9222


def ensure_config_dir():
    """Create config directory if it doesn't exist."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def find_chrome() -> str:
    """Find Chrome executable."""
    candidates = [
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ]

    for candidate in candidates:
        try:
            result = subprocess.run(
                ["which", candidate],
                capture_output=True,
                text=True
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except Exception:
            continue

    raise RuntimeError("Chrome not found. Install google-chrome or chromium.")


def is_cdp_available() -> bool:
    """Check if Chrome DevTools Protocol is responding."""
    try:
        resp = requests.get(f"http://localhost:{CDP_PORT}/json/version", timeout=2)
        return resp.status_code == 200
    except Exception:
        return False


def kill_existing_chrome():
    """Kill any existing Chrome instance using our profile."""
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text().strip())
            subprocess.run(["kill", str(pid)], capture_output=True)
            time.sleep(1)
        except Exception:
            pass
        PID_FILE.unlink(missing_ok=True)


def launch_chrome(headless: bool = False, wait_for_login: bool = True) -> subprocess.Popen:
    """
    Launch Chrome with DevTools Protocol enabled.

    Args:
        headless: Run without GUI (for token refresh)
        wait_for_login: Whether to wait for user to log in

    Returns:
        Chrome process handle
    """
    ensure_config_dir()
    kill_existing_chrome()

    chrome_path = find_chrome()

    args = [
        chrome_path,
        f"--user-data-dir={CHROME_PROFILE}",
        f"--remote-debugging-port={CDP_PORT}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-client-side-phishing-detection",
        "--disable-default-apps",
        "--disable-extensions",
        "--disable-hang-monitor",
        "--disable-popup-blocking",
        "--disable-prompt-on-repost",
        "--disable-sync",
        "--disable-translate",
        "--metrics-recording-only",
        "--safebrowsing-disable-auto-update",
    ]

    if headless:
        args.append("--headless=new")

    args.append(AISTUDIO_URL)

    proc = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Save PID for cleanup
    PID_FILE.write_text(str(proc.pid))

    # Wait for CDP to be available
    for _ in range(30):
        if is_cdp_available():
            break
        time.sleep(0.5)
    else:
        proc.kill()
        raise RuntimeError("Chrome failed to start with DevTools Protocol")

    return proc


def get_cdp_targets() -> list[dict]:
    """Get available CDP debugging targets."""
    resp = requests.get(f"http://localhost:{CDP_PORT}/json")
    resp.raise_for_status()
    return resp.json()


def extract_cookies_via_cdp() -> dict:
    """
    Connect to Chrome DevTools Protocol and extract cookies.

    Returns:
        Dict with cookies, SAPISIDHASH computation data, and metadata
    """
    import websocket

    targets = get_cdp_targets()

    # Find a page target (prefer aistudio.google.com)
    target = None
    for t in targets:
        if t.get("type") == "page":
            if "aistudio.google.com" in t.get("url", ""):
                target = t
                break
            if target is None:
                target = t

    if not target:
        raise RuntimeError("No page target found in Chrome")

    ws_url = target["webSocketDebuggerUrl"]
    ws = websocket.create_connection(ws_url, timeout=30)

    try:
        # Get all cookies
        ws.send(json.dumps({
            "id": 1,
            "method": "Network.getAllCookies"
        }))

        result = json.loads(ws.recv())
        all_cookies = result.get("result", {}).get("cookies", [])

    finally:
        ws.close()

    # Filter for Google cookies
    google_cookies = [
        c for c in all_cookies
        if any(domain in c.get("domain", "") for domain in [
            "google.com",
            ".google.com",
            "aistudio.google.com",
        ])
    ]

    # Build cookie string
    cookie_string = "; ".join([
        f"{c['name']}={c['value']}"
        for c in google_cookies
    ])

    # Extract SAPISID for SAPISIDHASH computation
    sapisid = None
    for c in google_cookies:
        if c["name"] == "SAPISID":
            sapisid = c["value"]
            break

    auth_data = {
        "cookies": cookie_string,
        "sapisid": sapisid,
        "extracted_at": time.time(),
        "cookie_count": len(google_cookies),
    }

    return auth_data


def compute_sapisidhash(sapisid: str, origin: str = AISTUDIO_URL) -> str:
    """
    Compute SAPISIDHASH for Google API authentication.

    This is required for many Google internal APIs.
    """
    timestamp = int(time.time())
    data = f"{timestamp} {sapisid} {origin}"
    hash_value = hashlib.sha1(data.encode()).hexdigest()
    return f"{timestamp}_{hash_value}"


def save_auth(auth_data: dict):
    """Save authentication data to disk."""
    ensure_config_dir()
    AUTH_FILE.write_text(json.dumps(auth_data, indent=2))


def load_auth() -> dict:
    """Load authentication data from disk."""
    if not AUTH_FILE.exists():
        raise RuntimeError(
            "Not authenticated. Run: gemini-cli auth"
        )

    auth_data = json.loads(AUTH_FILE.read_text())

    # Check if auth is stale (older than 6 hours)
    extracted_at = auth_data.get("extracted_at", 0)
    age_hours = (time.time() - extracted_at) / 3600

    if age_hours > 6:
        print(f"Warning: Auth is {age_hours:.1f} hours old. Consider refreshing.")

    return auth_data


def interactive_auth():
    """
    Interactive authentication flow.

    Launches Chrome, waits for user to log in, extracts cookies.
    """
    print("=" * 60)
    print("Google AI Studio Authentication")
    print("=" * 60)
    print()
    print("Launching Chrome...")
    print("  1. Log in to your Google account if prompted")
    print("  2. Make sure you can see the AI Studio interface")
    print("  3. Press Enter here when ready")
    print()

    proc = launch_chrome(headless=False)

    def cleanup(sig=None, frame=None):
        proc.kill()
        kill_existing_chrome()
        if sig:
            sys.exit(1)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    try:
        input("Press Enter after logging in to Google AI Studio...")

        print("\nExtracting cookies...")
        auth_data = extract_cookies_via_cdp()

        if not auth_data.get("sapisid"):
            print("Warning: SAPISID cookie not found. Some features may not work.")

        save_auth(auth_data)

        print(f"\n✓ Authentication saved to {AUTH_FILE}")
        print(f"  Cookies extracted: {auth_data['cookie_count']}")

    finally:
        cleanup()


def headless_refresh() -> bool:
    """
    Attempt headless token refresh using saved Chrome profile.

    Returns:
        True if refresh succeeded, False otherwise
    """
    if not CHROME_PROFILE.exists():
        return False

    print("Attempting headless token refresh...")

    try:
        proc = launch_chrome(headless=True)
        time.sleep(5)  # Wait for page to load

        auth_data = extract_cookies_via_cdp()
        save_auth(auth_data)

        proc.kill()
        kill_existing_chrome()

        print("✓ Token refresh successful")
        return True

    except Exception as e:
        print(f"✗ Headless refresh failed: {e}")
        kill_existing_chrome()
        return False


def get_auth_headers() -> dict:
    """
    Get authentication headers for API requests.

    Returns dict with Cookie and Authorization headers.
    """
    auth_data = load_auth()

    headers = {
        "Cookie": auth_data["cookies"],
    }

    # Add SAPISIDHASH if we have SAPISID
    if auth_data.get("sapisid"):
        sapisidhash = compute_sapisidhash(auth_data["sapisid"])
        headers["Authorization"] = f"SAPISIDHASH {sapisidhash}"

    return headers


if __name__ == "__main__":
    interactive_auth()
