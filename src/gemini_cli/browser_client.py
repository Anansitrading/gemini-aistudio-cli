"""
Browser automation client for Google AI Studio.

Uses Playwright to automate file uploads and prompt submissions,
leveraging browser-level rate limits.
"""

import os
import time
import shutil
from pathlib import Path
from typing import Optional


class BrowserClient:
    """
    Automates Google AI Studio via browser.

    Uploads files, submits prompts, and extracts responses
    using the browser's authenticated session.
    """

    AISTUDIO_URL = "https://aistudio.google.com/prompts/new_chat"
    PROFILE_DIR = Path.home() / ".gemini-cli" / "chrome-profile"

    def __init__(self, headless: bool = True):
        self.headless = headless
        self._browser = None
        self._context = None
        self._page = None
        self._playwright = None

    def _ensure_playwright(self):
        """Install playwright if needed."""
        try:
            from playwright.sync_api import sync_playwright
            return sync_playwright
        except ImportError:
            print("Installing playwright...")
            os.system("pip install playwright -q")
            os.system("playwright install chromium")
            from playwright.sync_api import sync_playwright
            return sync_playwright

    def start(self):
        """Start browser with dedicated Gemini CLI profile."""
        sync_playwright = self._ensure_playwright()

        self._playwright = sync_playwright().start()

        # Create profile directory if needed
        self.PROFILE_DIR.mkdir(parents=True, exist_ok=True)

        print(f"Using profile: {self.PROFILE_DIR}")

        # Launch with persistent context (saves login across sessions)
        self._context = self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.PROFILE_DIR),
            headless=self.headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )

        self._page = self._context.new_page()
        self._page.goto(self.AISTUDIO_URL, wait_until="networkidle", timeout=60000)

        # Check if we need to login
        if "accounts.google.com" in self._page.url:
            if self.headless:
                raise RuntimeError(
                    "Not logged in. Please run 'gemini-cli auth' first to log in."
                )
            else:
                print("\n" + "=" * 50)
                print("Please log in to your Google account in the browser.")
                print("After logging in, you'll be redirected to AI Studio.")
                print("=" * 50 + "\n")
                # Wait for user to log in
                self._page.wait_for_url("**/aistudio.google.com/**", timeout=300000)
                print("Login successful!")

        self._wait_for_studio_ready()

    def _wait_for_studio_ready(self, timeout: float = 30.0):
        """Wait for AI Studio to be ready."""
        # Wait for the textarea to appear
        self._page.wait_for_selector("textarea", timeout=timeout * 1000)
        time.sleep(1)  # Extra wait for JS to initialize

    def upload_file(self, file_path: str) -> str:
        """Upload a file to AI Studio."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        print(f"Uploading {path.name}...")

        # Click the attach button to open menu
        attach_btn = self._page.locator('[aria-label*="Insert images"]')
        if attach_btn.count() == 0:
            attach_btn = self._page.locator('button[aria-haspopup="menu"]').filter(
                has=self._page.locator('text=add_circle')
            )

        attach_btn.first.click()
        time.sleep(0.3)

        # Set up file chooser handler BEFORE clicking Upload files
        with self._page.expect_file_chooser() as fc_info:
            # Click "Upload files" menu item
            upload_menu = self._page.locator('text=Upload files')
            upload_menu.click()

        # Handle the file chooser
        file_chooser = fc_info.value
        file_chooser.set_files(str(path))

        print("  Waiting for upload to complete...")

        # Wait for upload indicator to appear and complete
        time.sleep(3)

        # Wait for any upload progress indicators to disappear
        progress = self._page.locator('[class*="progress"], [class*="loading"], [role="progressbar"]')
        if progress.count() > 0:
            try:
                progress.first.wait_for(state="hidden", timeout=120000)
            except:
                pass

        # Wait for file to appear in the UI (look for file name or video preview)
        time.sleep(2)

        print(f"✓ Uploaded {path.name}")
        return path.name

    def send_prompt(self, prompt: str, wait_for_response: bool = True) -> str:
        """Send a prompt and get the response."""
        # Find and fill the textarea
        textarea = self._page.locator("textarea").first
        textarea.click()
        textarea.fill(prompt)

        # Small delay to ensure text is registered
        time.sleep(0.3)

        # Click Run button
        run_selectors = [
            'button:has-text("Run")',
            '[aria-label*="Run"]',
            'button:has-text("Submit")',
            '[data-testid*="submit"]',
        ]

        clicked = False
        for selector in run_selectors:
            run_btn = self._page.locator(selector)
            if run_btn.count() > 0:
                # Wait for button to be enabled
                try:
                    run_btn.first.wait_for(state="visible", timeout=5000)
                    if run_btn.first.is_enabled():
                        run_btn.first.click()
                        clicked = True
                        break
                except:
                    pass

        if not clicked:
            # Fallback to Ctrl+Enter
            textarea.press("Control+Enter")

        if not wait_for_response:
            return ""

        return self._wait_for_response()

    def _wait_for_response(self, timeout: float = 300.0) -> str:
        """Wait for and extract the model's response."""
        print("Waiting for response...")

        start_time = time.time()
        last_text = ""
        stable_count = 0

        # Possible selectors for response content
        response_selectors = [
            '[data-message-author="model"]',
            '[class*="model-response"]',
            '[class*="assistant-message"]',
            '[class*="response-content"]',
            '[role="article"]',
            '.markdown-body',
            '[class*="message-content"]',
        ]

        while time.time() - start_time < timeout:
            for selector in response_selectors:
                response_elements = self._page.locator(selector)

                if response_elements.count() > 0:
                    try:
                        current_text = response_elements.last.inner_text()

                        # Check if response is stable (not still streaming)
                        if current_text == last_text and len(current_text) > 10:
                            stable_count += 1
                            if stable_count >= 4:  # Stable for 4 checks (2 seconds)
                                print("✓ Response received")
                                return current_text.strip()
                        else:
                            stable_count = 0
                            last_text = current_text
                    except:
                        pass

            time.sleep(0.5)

        if last_text:
            print("✓ Response received (timeout but have content)")
            return last_text.strip()

        raise TimeoutError("Response timed out - no content received")

    def analyze_video(self, video_path: str, prompt: str) -> str:
        """Upload a video and analyze it with a prompt."""
        self.upload_file(video_path)
        time.sleep(2)  # Wait for file to be processed
        return self.send_prompt(prompt)

    def close(self):
        """Close browser (keeps profile for next session)."""
        if self._context:
            try:
                self._context.close()
            except Exception:
                pass
        if self._playwright:
            try:
                self._playwright.stop()
            except Exception:
                pass

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *args):
        self.close()


def analyze_video(video_path: str, prompt: str, headless: bool = True) -> str:
    """Convenience function to analyze a video."""
    with BrowserClient(headless=headless) as client:
        return client.analyze_video(video_path, prompt)
