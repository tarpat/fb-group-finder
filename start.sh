#!/usr/bin/env bash
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# Create virtual environment if it doesn't exist
if [ ! -d ".venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
fi

source .venv/bin/activate

# Install dependencies if fastmcp isn't importable
if ! python -c "import fastmcp" 2>/dev/null; then
    echo "Installing dependencies..."
    pip install -e . --quiet
fi

# Install Playwright Chromium if not present
if ! python -c "from playwright.sync_api import sync_playwright; p = sync_playwright().start(); p.chromium.executable_path; p.stop()" 2>/dev/null; then
    echo "Installing Chromium for Playwright..."
    playwright install chromium
fi

echo "Starting MCP server..."
python server.py
