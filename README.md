# Gemini CLI

A command-line tool for analyzing videos with Google AI Studio using browser-level rate limits.

## Why This Exists

Google AI Studio's browser interface has **significantly higher rate limits** than the official Gemini API. This CLI uses browser automation to access those browser-level limits, allowing you to process more videos without hitting quota restrictions.

## Features

- **Video Analysis**: Upload .mp4 files and ask questions about them
- **Browser Rate Limits**: Uses browser automation to get higher rate limits than API
- **Persistent Login**: Saves your Google login for reuse across sessions
- **Headless Mode**: Runs without visible browser after initial authentication

## Requirements

| Requirement | Version | Purpose |
|-------------|---------|---------|
| Python | 3.10+ | Runtime |
| Playwright | Auto-installed | Browser automation |

---

## Installation

### Linux (Ubuntu/Debian)

```bash
# 1. Clone the repository
git clone https://github.com/Anansitrading/gemini-aistudio-cli.git
cd gemini-cli

# 2. Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -e .

# 4. Install Playwright browsers
playwright install chromium

# 5. Install system dependencies for Playwright (if needed)
playwright install-deps chromium
```

### Linux (Fedora/RHEL)

```bash
# 1. Clone the repository
git clone https://github.com/Anansitrading/gemini-aistudio-cli.git
cd gemini-cli

# 2. Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -e .

# 4. Install Playwright browsers
playwright install chromium

# 5. Install system dependencies
sudo dnf install -y libX11 libXcomposite libXdamage libXext libXfixes \
    libXrandr libdrm mesa-libgbm pango alsa-lib atk cups-libs
```

### Windows

```powershell
# 1. Clone the repository
git clone https://github.com/Anansitrading/gemini-aistudio-cli.git
cd gemini-cli

# 2. Create virtual environment
python -m venv .venv
.venv\Scripts\activate

# 3. Install dependencies
pip install -e .

# 4. Install Playwright browsers
playwright install chromium
```

### macOS

```bash
# 1. Clone the repository
git clone https://github.com/Anansitrading/gemini-aistudio-cli.git
cd gemini-cli

# 2. Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -e .

# 4. Install Playwright browsers
playwright install chromium
```

---

## Quick Start

### 1. Authenticate

```bash
# Linux/macOS
source .venv/bin/activate
gemini-cli auth

# Windows
.venv\Scripts\activate
gemini-cli auth
```

This will:
1. Open a browser window
2. Navigate to Google AI Studio
3. Wait for you to log in
4. Save your session for future use

### 2. Analyze Videos

```bash
# Simple question about a video
gemini-cli ask video.mp4 "What's happening in this video?"

# Show browser window (useful for debugging)
gemini-cli ask video.mp4 "Summarize the key points" --visible
```

---

## Commands

### `gemini-cli auth`

Interactive authentication. Opens a browser window for Google login.

```bash
gemini-cli auth
```

### `gemini-cli ask VIDEO PROMPT`

Analyze a video with a prompt using browser automation.

```bash
gemini-cli ask video.mp4 "Describe what you see"
gemini-cli ask video.mp4 "List all text visible"
gemini-cli ask video.mp4 "Transcribe the speech" --visible
```

Options:
- `--visible`: Show browser window (default: headless)

### `gemini-cli chat`

Interactive chat mode (uses API, not browser).

```bash
# Chat without video
gemini-cli chat

# Chat with video context
gemini-cli chat --video video.mp4
```

### `gemini-cli upload VIDEO`

Upload a video without asking a question.

```bash
gemini-cli upload video.mp4 --wait
```

### `gemini-cli list`

List all uploaded files.

### `gemini-cli delete FILE_ID`

Delete an uploaded file.

```bash
gemini-cli delete files/abc123
gemini-cli delete abc123 --yes  # Skip confirmation
```

### `gemini-cli status`

Show authentication status.

---

## Supported Video Formats

- `.mp4` (video/mp4)
- `.mpeg` (video/mpeg)
- `.mov` (video/quicktime)
- `.avi` (video/x-msvideo)
- `.webm` (video/webm)
- `.mkv` (video/x-matroska)
- `.flv` (video/x-flv)
- `.wmv` (video/x-ms-wmv)
- `.3gp` (video/3gpp)

---

## Configuration

All configuration is stored in `~/.gemini-cli/` (Linux/macOS) or `%USERPROFILE%\.gemini-cli\` (Windows):

| File | Purpose |
|------|---------|
| `chrome-profile/` | Browser profile with saved Google login |

---

## Troubleshooting

### "Not logged in" error

Run `gemini-cli auth` to authenticate.

### Browser fails to launch (Linux)

Install Playwright system dependencies:
```bash
playwright install-deps chromium
```

### Browser fails to launch (Windows)

Make sure you have the latest Windows updates installed. Run:
```powershell
playwright install chromium
```

### Video upload fails

1. Check file size (large videos take time)
2. Verify the format is supported
3. Check your internet connection
4. Try a smaller test video first

### Headless mode fails after auth

The browser profile may be corrupted. Delete it and re-authenticate:
```bash
# Linux/macOS
rm -rf ~/.gemini-cli/chrome-profile
gemini-cli auth

# Windows
rmdir /s %USERPROFILE%\.gemini-cli\chrome-profile
gemini-cli auth
```

---

## API Rate Limits

Browser session limits are significantly higher than API limits:

| Limit Type | API | Browser (this tool) |
|------------|-----|---------------------|
| Requests/min | ~60 | ~1000+ |
| Tokens/day | Limited | Much higher |

Note: Actual limits depend on your account type and Google's policies.

---

## Development

### Running from source

```bash
# Activate virtual environment
source .venv/bin/activate  # Linux/macOS
.venv\Scripts\activate     # Windows

# Run directly
python -m src.gemini_cli.cli --help
```

### Project structure

```
gemini-cli/
├── src/
│   └── gemini_cli/
│       ├── __init__.py
│       ├── cli.py           # CLI entry point
│       ├── browser_client.py # Browser automation
│       ├── client.py        # API client (for chat)
│       └── auth.py          # Authentication helpers
├── pyproject.toml
├── requirements.txt
└── README.md
```

---

## License

MIT License
