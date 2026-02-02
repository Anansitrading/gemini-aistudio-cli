#!/usr/bin/env python3
"""
Extract Google cookies from existing Chrome profile.

This script extracts cookies from your current Chrome installation
without needing to log in again.

Usage:
    python3 scripts/extract-cookies.py
"""

import json
import os
import sqlite3
import shutil
import time
from pathlib import Path
from typing import Optional

# Chrome cookie database locations
CHROME_COOKIE_PATHS = [
    Path.home() / ".config/google-chrome/Default/Cookies",
    Path.home() / ".config/google-chrome/Profile 1/Cookies",
    Path.home() / ".config/chromium/Default/Cookies",
    Path.home() / "Library/Application Support/Google/Chrome/Default/Cookies",  # macOS
]

# Gemini CLI config
CONFIG_DIR = Path.home() / ".gemini-cli"
AUTH_FILE = CONFIG_DIR / "auth.json"


def find_chrome_cookies() -> Optional[Path]:
    """Find Chrome cookie database."""
    for path in CHROME_COOKIE_PATHS:
        if path.exists():
            return path
    return None


def decrypt_chrome_cookie_value(encrypted_value: bytes, key: Optional[bytes] = None) -> Optional[str]:
    """
    Decrypt Chrome cookie value.

    Note: On Linux, Chrome uses a simple encryption with a hardcoded key.
    On macOS/Windows, it uses the system keychain which is more complex.
    """
    try:
        # Linux uses a simple v10/v11 prefix followed by AES-encrypted data
        if encrypted_value[:3] == b'v10' or encrypted_value[:3] == b'v11':
            # Try to decrypt using secretstorage (Linux GNOME keyring)
            try:
                import secretstorage
                bus = secretstorage.dbus_init()
                collection = secretstorage.get_default_collection(bus)

                # Get Chrome's encryption key
                for item in collection.get_all_items():
                    if 'chrome' in item.get_label().lower():
                        key = item.get_secret()
                        break
            except Exception:
                # Fallback: Chrome on Linux often uses a hardcoded key
                # This is "peanuts" hashed with SHA-1, used as default
                key = b'peanuts'

            # Decrypt with PBKDF2 + AES-CBC
            from Crypto.Cipher import AES
            from Crypto.Protocol.KDF import PBKDF2

            salt = b'saltysalt'
            iterations = 1
            key_length = 16

            derived_key = PBKDF2(key, salt, dkLen=key_length, count=iterations)

            iv = b' ' * 16
            cipher = AES.new(derived_key, AES.MODE_CBC, iv)

            decrypted = cipher.decrypt(encrypted_value[3:])
            # Remove padding
            return decrypted.rstrip(b'\x00').rstrip().decode('utf-8', errors='ignore')

    except Exception as e:
        pass

    return None


def extract_cookies_from_db(db_path: Path) -> dict:
    """
    Extract Google cookies from Chrome SQLite database.

    Returns dict with cookie string and metadata.
    """
    # Copy the database to avoid locking issues
    temp_db = Path("/tmp/chrome_cookies_copy.db")
    shutil.copy2(db_path, temp_db)

    try:
        conn = sqlite3.connect(str(temp_db))
        cursor = conn.cursor()

        # Query for Google cookies
        # Schema varies by Chrome version
        try:
            # Newer Chrome versions
            cursor.execute("""
                SELECT host_key, name, value, encrypted_value
                FROM cookies
                WHERE host_key LIKE '%google.com%'
                   OR host_key LIKE '%googleapis.com%'
            """)
        except sqlite3.OperationalError:
            # Older schema
            cursor.execute("""
                SELECT host_key, name, value, encrypted_value
                FROM cookies
                WHERE host_key LIKE '%google.com%'
            """)

        cookies = []
        sapisid = None

        for host, name, value, encrypted_value in cursor.fetchall():
            # Try to get the value
            cookie_value = value

            if not cookie_value and encrypted_value:
                # Try to decrypt
                decrypted = decrypt_chrome_cookie_value(encrypted_value)
                if decrypted:
                    cookie_value = decrypted

            if cookie_value:
                cookies.append(f"{name}={cookie_value}")

                if name == "SAPISID":
                    sapisid = cookie_value

        conn.close()

        return {
            "cookies": "; ".join(cookies),
            "sapisid": sapisid,
            "extracted_at": time.time(),
            "cookie_count": len(cookies),
            "source": str(db_path),
        }

    finally:
        temp_db.unlink(missing_ok=True)


def extract_cookies_via_cdp() -> Optional[dict]:
    """
    Extract cookies via Chrome DevTools Protocol.

    This is more reliable but requires Chrome to be running
    with remote debugging enabled.
    """
    import subprocess
    import requests
    import websocket

    # Check if Chrome is already running with CDP
    try:
        resp = requests.get("http://localhost:9222/json/version", timeout=2)
        if resp.status_code != 200:
            return None
    except Exception:
        return None

    # Get targets
    targets = requests.get("http://localhost:9222/json").json()

    # Find a suitable target
    target = None
    for t in targets:
        if t.get("type") == "page":
            target = t
            break

    if not target:
        return None

    # Connect and get cookies
    ws_url = target["webSocketDebuggerUrl"]
    ws = websocket.create_connection(ws_url, timeout=30)

    try:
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
            "google.com", ".google.com", "googleapis.com"
        ])
    ]

    cookie_string = "; ".join([
        f"{c['name']}={c['value']}"
        for c in google_cookies
    ])

    sapisid = None
    for c in google_cookies:
        if c["name"] == "SAPISID":
            sapisid = c["value"]
            break

    return {
        "cookies": cookie_string,
        "sapisid": sapisid,
        "extracted_at": time.time(),
        "cookie_count": len(google_cookies),
        "source": "cdp",
    }


def save_auth(auth_data: dict):
    """Save authentication data."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    AUTH_FILE.write_text(json.dumps(auth_data, indent=2))
    print(f"✓ Saved to {AUTH_FILE}")


def main():
    print("=" * 50)
    print("Chrome Cookie Extractor for Gemini CLI")
    print("=" * 50)
    print()

    # Method 1: Try CDP if Chrome is running with debugging
    print("Trying CDP extraction...")
    auth_data = extract_cookies_via_cdp()

    if auth_data and auth_data.get("cookie_count", 0) > 0:
        print(f"✓ Extracted {auth_data['cookie_count']} cookies via CDP")
        save_auth(auth_data)
        return 0

    # Method 2: Try direct database extraction
    print("Trying database extraction...")
    db_path = find_chrome_cookies()

    if not db_path:
        print("✗ Chrome cookie database not found")
        print()
        print("Please run: gemini-cli auth")
        return 1

    print(f"  Found: {db_path}")

    try:
        auth_data = extract_cookies_from_db(db_path)

        if auth_data.get("cookie_count", 0) > 0:
            print(f"✓ Extracted {auth_data['cookie_count']} cookies")

            if not auth_data.get("sapisid"):
                print("⚠ Warning: SAPISID not found. Some features may not work.")
                print("  This might mean cookies are encrypted.")
                print("  Try: gemini-cli auth (uses CDP which handles encryption)")

            save_auth(auth_data)
            print()
            print("Note: If API calls fail, run 'gemini-cli auth' for proper extraction.")
            return 0
        else:
            print("✗ No Google cookies found")
            print()
            print("Make sure you're logged into Google AI Studio in Chrome.")
            print("Then run: gemini-cli auth")
            return 1

    except Exception as e:
        print(f"✗ Extraction failed: {e}")
        print()
        print("Cookie extraction requires Chrome to be closed or running with debugging.")
        print("Try: gemini-cli auth")
        return 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
