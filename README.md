# UT Austin Facebook Group Researcher — MCP Server

A local MCP server that searches Facebook Groups to find subletting and housing communities near UT Austin. Built with **FastMCP** and **Playwright**.

## Prerequisites

- **Python 3.10+**
- **macOS** (tested on MacBook Air)

## Setup

```bash
cd FB_Groups_Finder

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -e .

# Install Playwright's Chromium browser
playwright install chromium
```

## Running the Server

### Standalone (for testing)

```bash
source .venv/bin/activate
python server.py
```

This starts the MCP server over **stdio** — it will wait for JSON-RPC messages on stdin.

### Connect to Claude Desktop

Add this to your Claude Desktop config (`~/Library/Application Support/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "fb-groups-finder": {
      "command": "/Users/tarunp/Documents/Computer Science/FB_Groups_Finder/.venv/bin/python",
      "args": [
        "/Users/tarunp/Documents/Computer Science/FB_Groups_Finder/server.py"
      ]
    }
  }
}
```

### Connect to Cursor

In Cursor, go to **Settings → MCP Servers → Add Server** and use the same command and args shown above.

## Usage Workflow

Once connected, use the tools in this order:

1. **`launch_browser(headless=False)`** — Opens Chromium with a persistent profile. Log in to Facebook manually on the first run.
2. **`wait_for_login()`** — Confirms that login succeeded.
3. **`search_fb_groups(query)`** — Search with queries like:
   - `"UT Austin Sublet"`
   - `"West Campus Austin Housing"`
   - `"UT Austin Male Roommates"`
4. **`get_group_details(group_url)`** — Get the full description and activity for a specific group.
5. **`export_results_to_markdown()`** — Produces a summary table and saves it to `results.md`.
6. **`close_browser()`** — Shuts down the browser when done.

## Tools Reference

| Tool | Description |
|------|-------------|
| `launch_browser` | Start Chromium with persistent Facebook session |
| `wait_for_login` | Poll until Facebook login is detected |
| `search_fb_groups` | Search groups by keyword, returns top 15 results |
| `get_group_details` | Scrape a group's About page for description & activity |
| `export_results_to_markdown` | Export all results as a Markdown table |
| `close_browser` | Close the browser session |

## Notes

- **First run** must be non-headless (`headless=False`) so you can log in. Cookies persist in `.fb_profile/` for future sessions.
- Random delays (1–5 seconds) are added between actions to avoid bot detection.
- Results are saved to `results.md` in the project root.
