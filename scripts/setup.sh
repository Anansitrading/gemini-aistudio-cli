#!/bin/bash
# Gemini CLI Setup Script
# =======================
#
# This script installs the Gemini CLI and its dependencies.
#
# Usage:
#   chmod +x scripts/setup.sh
#   ./scripts/setup.sh

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}======================================${NC}"
echo -e "${BLUE}Gemini CLI Setup${NC}"
echo -e "${BLUE}======================================${NC}"
echo

# Get script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV_DIR="$PROJECT_DIR/.venv"

cd "$PROJECT_DIR"

# =============================================================================
# Step 1: Check Python
# =============================================================================

echo -e "${BLUE}Step 1: Checking Python${NC}"
echo "------------------------"

if ! command -v python3 &> /dev/null; then
    echo -e "${RED}Python 3 is not installed. Please install Python 3.10+${NC}"
    exit 1
fi

PYTHON_VERSION=$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:2])))')
echo -e "${GREEN}Python version: $PYTHON_VERSION${NC}"

# Check version is 3.10+
MAJOR=$(echo $PYTHON_VERSION | cut -d. -f1)
MINOR=$(echo $PYTHON_VERSION | cut -d. -f2)

if [ "$MAJOR" -lt 3 ] || ([ "$MAJOR" -eq 3 ] && [ "$MINOR" -lt 10 ]); then
    echo -e "${RED}Python 3.10+ required. Found: $PYTHON_VERSION${NC}"
    exit 1
fi

echo

# =============================================================================
# Step 2: Check Chrome
# =============================================================================

echo -e "${BLUE}Step 2: Checking Chrome${NC}"
echo "------------------------"

CHROME_PATH=""
for cmd in google-chrome google-chrome-stable chromium chromium-browser; do
    if command -v $cmd &> /dev/null; then
        CHROME_PATH=$(which $cmd)
        break
    fi
done

if [ -z "$CHROME_PATH" ]; then
    echo -e "${YELLOW}Chrome not found. Installing...${NC}"

    if [[ "$OSTYPE" == "linux-gnu"* ]]; then
        # Debian/Ubuntu
        if command -v apt &> /dev/null; then
            wget -q -O - https://dl.google.com/linux/linux_signing_key.pub | sudo gpg --dearmor -o /usr/share/keyrings/google-chrome.gpg 2>/dev/null || true
            echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] http://dl.google.com/linux/chrome/deb/ stable main" | sudo tee /etc/apt/sources.list.d/google-chrome.list > /dev/null
            sudo apt update && sudo apt install -y google-chrome-stable
        fi
    elif [[ "$OSTYPE" == "darwin"* ]]; then
        # macOS
        if command -v brew &> /dev/null; then
            brew install --cask google-chrome
        else
            echo -e "${RED}Please install Chrome manually: https://www.google.com/chrome/${NC}"
            exit 1
        fi
    fi

    CHROME_PATH=$(which google-chrome 2>/dev/null || which chromium 2>/dev/null)
fi

if [ -n "$CHROME_PATH" ]; then
    echo -e "${GREEN}Chrome found: $CHROME_PATH${NC}"
else
    echo -e "${RED}Chrome installation failed. Please install manually.${NC}"
    exit 1
fi

echo

# =============================================================================
# Step 3: Create virtual environment and install
# =============================================================================

echo -e "${BLUE}Step 3: Installing Gemini CLI${NC}"
echo "-------------------------------"

# Create virtual environment
if [ ! -d "$VENV_DIR" ]; then
    echo -e "${YELLOW}Creating virtual environment...${NC}"
    python3 -m venv "$VENV_DIR"
fi

# Activate and install
source "$VENV_DIR/bin/activate"

# Upgrade pip
pip install --upgrade pip --quiet

# Install in editable mode for development
pip install -e "$PROJECT_DIR"

# Create wrapper scripts in /usr/local/bin (or ~/bin)
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"

cat > "$BIN_DIR/gemini-cli" << EOF
#!/bin/bash
source "$VENV_DIR/bin/activate"
exec "$VENV_DIR/bin/gemini-cli" "\$@"
EOF
chmod +x "$BIN_DIR/gemini-cli"

cat > "$BIN_DIR/gemini-cli-refresh" << EOF
#!/bin/bash
source "$VENV_DIR/bin/activate"
exec "$VENV_DIR/bin/gemini-cli-refresh" "\$@"
EOF
chmod +x "$BIN_DIR/gemini-cli-refresh"

echo -e "${GREEN}gemini-cli installed successfully${NC}"
"$VENV_DIR/bin/gemini-cli" --version

# Add to PATH if not already
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo -e "${YELLOW}Adding $BIN_DIR to PATH...${NC}"
    echo "export PATH=\"$BIN_DIR:\$PATH\"" >> "$HOME/.bashrc"
    export PATH="$BIN_DIR:$PATH"
fi

echo

# =============================================================================
# Step 4: Create config directory
# =============================================================================

echo -e "${BLUE}Step 4: Creating config directory${NC}"
echo "----------------------------------"

CONFIG_DIR="$HOME/.gemini-cli"
mkdir -p "$CONFIG_DIR"
echo -e "${GREEN}Config directory: $CONFIG_DIR${NC}"

echo

# =============================================================================
# Summary
# =============================================================================

echo -e "${BLUE}======================================${NC}"
echo -e "${GREEN}Setup Complete!${NC}"
echo -e "${BLUE}======================================${NC}"
echo
echo "Next steps:"
echo "  1. Authenticate: gemini-cli auth"
echo "  2. Analyze a video: gemini-cli ask video.mp4 \"What's happening?\""
echo "  3. Start refresh daemon: gemini-cli-refresh start"
echo
echo "Commands:"
echo "  gemini-cli auth          # Log in to Google AI Studio"
echo "  gemini-cli ask FILE Q    # Ask about a video"
echo "  gemini-cli chat --video  # Interactive chat with video"
echo "  gemini-cli list          # List uploaded files"
echo "  gemini-cli-refresh start # Keep cookies fresh"
echo
