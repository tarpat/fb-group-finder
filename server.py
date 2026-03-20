"""
UT Austin Facebook Group Researcher — MCP Server

An MCP server that uses Playwright to search Facebook Groups,
extract group details, and export results for subletting research.
"""

import asyncio
import json
import random
import os
from pathlib import Path
from typing import Optional

from fastmcp import FastMCP
from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------
mcp = FastMCP(
    "FB Groups Finder",
    instructions=(
        "Use this server to search Facebook Groups related to UT Austin "
        "subletting and housing. Start by calling `launch_browser` to open "
        "a browser session (you will need to log in manually on the first "
        "run). Then use `search_fb_groups` and `get_group_details` to gather "
        "data. Finally, call `export_results_to_markdown` to get a summary."
    ),
)

# ---------------------------------------------------------------------------
# Shared state
# ---------------------------------------------------------------------------
_browser: Optional[Browser] = None
_context: Optional[BrowserContext] = None
_page: Optional[Page] = None
_playwright_instance = None
_collected_groups: list[dict] = []

PROFILE_DIR = Path(__file__).parent / ".fb_profile"


async def _human_delay(low: float = 1.0, high: float = 3.0) -> None:
    """Sleep a random duration to mimic human behaviour."""
    await asyncio.sleep(random.uniform(low, high))


async def _ensure_page() -> Page:
    """Return the active page, raising a helpful error if not launched."""
    if _page is None:
        raise RuntimeError(
            "Browser not launched. Call the `launch_browser` tool first."
        )
    return _page


# ---------------------------------------------------------------------------
# Tool: launch_browser
# ---------------------------------------------------------------------------
@mcp.tool()
async def launch_browser(headless: bool = False) -> str:
    """Launch a Chromium browser with a persistent profile for Facebook login.

    On the FIRST run, set `headless=False` (default) so you can manually log
    in to Facebook. The session cookies are saved to disk so future runs can
    reuse them.

    Args:
        headless: Run the browser without a visible window. Default False.
    """
    global _browser, _context, _page, _playwright_instance

    if _page is not None:
        return "Browser is already running."

    PROFILE_DIR.mkdir(exist_ok=True)

    _playwright_instance = await async_playwright().start()

    # Use a persistent context so cookies/localStorage survive across runs.
    _context = await _playwright_instance.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE_DIR),
        headless=headless,
        viewport={"width": 1280, "height": 900},
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        args=[
            "--disable-blink-features=AutomationControlled",
        ],
    )

    _page = _context.pages[0] if _context.pages else await _context.new_page()

    # Navigate to Facebook so the user can verify login state.
    await _page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
    await _human_delay(2, 4)

    return (
        "Browser launched with persistent profile at "
        f"{PROFILE_DIR.resolve()}.\n\n"
        "If you are NOT logged in, please log in manually in the browser "
        "window now, then call `wait_for_login` to confirm."
    )


# ---------------------------------------------------------------------------
# Tool: wait_for_login
# ---------------------------------------------------------------------------
@mcp.tool()
async def wait_for_login() -> str:
    """Wait until the user has finished logging in to Facebook manually.

    Call this after `launch_browser` if the user needs to authenticate.
    It polls until a logged-in indicator is detected (up to 120 seconds).
    """
    page = await _ensure_page()

    for _ in range(60):
        # Check for common logged-in indicators.
        logged_in = await page.evaluate(
            """() => {
                return document.querySelector('[aria-label="Facebook"]') !== null
                    || document.querySelector('[aria-label="Your profile"]') !== null
                    || document.querySelector('[data-pagelet="Stories"]') !== null
                    || document.querySelector('div[role="banner"]') !== null;
            }"""
        )
        url = page.url
        if logged_in and "login" not in url and "checkpoint" not in url:
            return "Login detected — you are signed in to Facebook."
        await asyncio.sleep(2)

    return (
        "Timed out waiting for login. Please make sure you are signed in "
        "and try again."
    )


# ---------------------------------------------------------------------------
# Tool: search_fb_groups
# ---------------------------------------------------------------------------
@mcp.tool()
async def search_fb_groups(query: str, max_results: int = 15) -> str:
    """Search Facebook Groups and return basic info for each result.

    Args:
        query: The search query (e.g. "UT Austin Sublet").
        max_results: Maximum number of groups to return (default 15).

    Returns:
        A JSON array of objects with keys: name, url, members, privacy.
    """
    page = await _ensure_page()

    search_url = f"https://www.facebook.com/groups/search/?q={query.replace(' ', '%20')}"
    await page.goto(search_url, wait_until="domcontentloaded")
    await _human_delay(3, 5)

    # Scroll a few times to load more results.
    for _ in range(4):
        await page.evaluate("window.scrollBy(0, window.innerHeight)")
        await _human_delay(1.5, 3.0)

    # Extract group cards from the page.
    results = await page.evaluate(
        """(maxResults) => {
            const groups = [];
            // Facebook renders group search results as link elements
            // pointing to /groups/<id>/ wrapped in cards.
            const links = document.querySelectorAll('a[href*="/groups/"]');
            const seen = new Set();

            for (const link of links) {
                const href = link.href;
                // Filter to actual group links (not generic nav).
                if (!href.match(/\\/groups\\/\\d+/)) continue;

                const groupUrl = href.split('?')[0];
                if (seen.has(groupUrl)) continue;
                seen.add(groupUrl);

                // Walk up to the card container for metadata text.
                let card = link;
                for (let i = 0; i < 8; i++) {
                    if (card.parentElement) card = card.parentElement;
                }

                const text = card.innerText || '';
                const lines = text.split('\\n').map(l => l.trim()).filter(Boolean);

                const name = lines[0] || 'Unknown';

                // Try to find member count (e.g. "12.3K members").
                let members = '';
                let privacy = '';
                for (const line of lines) {
                    if (/member/i.test(line)) {
                        members = line;
                    }
                    if (/public|private/i.test(line) && !privacy) {
                        privacy = /public/i.test(line) ? 'Public' : 'Private';
                    }
                }

                groups.push({ name, url: groupUrl, members, privacy });
                if (groups.length >= maxResults) break;
            }
            return groups;
        }""",
        max_results,
    )

    # Merge into collected groups (dedup by URL).
    existing_urls = {g["url"] for g in _collected_groups}
    for g in results:
        if g["url"] not in existing_urls:
            g["query"] = query
            _collected_groups.append(g)
            existing_urls.add(g["url"])

    return json.dumps(results, indent=2)


# ---------------------------------------------------------------------------
# Tool: find_possible_fb_groups
# ---------------------------------------------------------------------------

_SUBLET_QUERIES: list[str] = [
    "UT Austin Sublet",
    "UT Austin Housing",
    "West Campus Austin Sublet",
    "West Campus Austin Housing",
    "Austin Student Housing",
    "UT Austin Roommates",
    "Austin Apartments for Rent Students",
    "UT Austin Off Campus Housing",
    "Austin Sublet Summer",
    "Hyde Park Austin Housing",
    "North Campus Austin Sublet",
    "Austin Texas Subletting",
    "UT Austin Lease Takeover",
]


@mcp.tool()
async def find_possible_fb_groups() -> str:
    """Run a comprehensive automated search for Facebook Groups where you can
    post a sublet or apartment listing near UT Austin.

    No arguments needed — runs 13 predefined queries covering known student
    housing neighbourhoods and group archetypes (sublets, roommates,
    off-campus housing, lease takeovers, etc.).

    Steps performed automatically:
      1. Clears any previously collected groups.
      2. Runs each query, collecting up to 15 results per query, deduped by URL.
      3. Returns a full Markdown table of every unique group found.

    Returns:
        A Markdown table: #, Group Name, Members, Privacy, Search Query, URL.
    """
    global _collected_groups
    page = await _ensure_page()

    _collected_groups = []

    total_queries = len(_SUBLET_QUERIES)
    for idx, query in enumerate(_SUBLET_QUERIES, 1):
        search_url = (
            "https://www.facebook.com/groups/search/?q="
            + query.replace(" ", "%20")
        )
        await page.goto(search_url, wait_until="domcontentloaded")
        await _human_delay(3, 5)

        for _ in range(4):
            await page.evaluate("window.scrollBy(0, window.innerHeight)")
            await _human_delay(1.5, 3.0)

        results = await page.evaluate(
            """(maxResults) => {
                const groups = [];
                const links = document.querySelectorAll('a[href*="/groups/"]');
                const seen = new Set();

                for (const link of links) {
                    const href = link.href;
                    if (!href.match(/\\/groups\\/\\d+/)) continue;

                    const groupUrl = href.split('?')[0];
                    if (seen.has(groupUrl)) continue;
                    seen.add(groupUrl);

                    let card = link;
                    for (let i = 0; i < 8; i++) {
                        if (card.parentElement) card = card.parentElement;
                    }

                    const text = card.innerText || '';
                    const lines = text.split('\\n').map(l => l.trim()).filter(Boolean);
                    const name = lines[0] || 'Unknown';

                    let members = '';
                    let privacy = '';
                    for (const line of lines) {
                        if (/member/i.test(line)) members = line;
                        if (/public|private/i.test(line) && !privacy) {
                            privacy = /public/i.test(line) ? 'Public' : 'Private';
                        }
                    }

                    groups.push({ name, url: groupUrl, members, privacy });
                    if (groups.length >= maxResults) break;
                }
                return groups;
            }""",
            15,
        )

        existing_urls = {g["url"] for g in _collected_groups}
        for g in results:
            if g["url"] not in existing_urls:
                g["query"] = query
                _collected_groups.append(g)
                existing_urls.add(g["url"])

        if idx < total_queries:
            await _human_delay(2.0, 4.0)

    if not _collected_groups:
        return (
            "No groups were found across all queries. "
            "Make sure you are logged in to Facebook and try again."
        )

    unique_queries = len(set(g.get("query", "") for g in _collected_groups))
    lines = [
        "# Facebook Groups — UT Austin Subletting Research",
        "",
        f"*{len(_collected_groups)} unique groups found across {unique_queries} search queries.*",
        "",
        "| # | Group Name | Members | Privacy | Search Query | URL |",
        "|---|-----------|---------|---------|-------------|-----|",
    ]

    for i, g in enumerate(_collected_groups, 1):
        name    = g.get("name", "—").replace("|", "\\|")
        members = g.get("members", "—")
        privacy = g.get("privacy", "—")
        query   = g.get("query", "—")
        url     = g.get("url", "")
        lines.append(f"| {i} | {name} | {members} | {privacy} | {query} | {url} |")

    lines.append("")
    lines.append(
        "*To enrich any row with a description, call `get_group_details(group_url)`.*"
    )

    md = "\n".join(lines)
    out_path = Path(__file__).parent / "results.md"
    out_path.write_text(md, encoding="utf-8")
    return md


# ---------------------------------------------------------------------------
# Tool: get_group_details
# ---------------------------------------------------------------------------
@mcp.tool()
async def get_group_details(group_url: str) -> str:
    """Navigate to a Facebook Group's About page and extract its description
    and activity metrics.

    Args:
        group_url: Full URL to the Facebook Group (e.g.
                   https://www.facebook.com/groups/123456).

    Returns:
        A JSON object with keys: name, description, members, privacy,
        posts_per_day, url.
    """
    page = await _ensure_page()

    about_url = group_url.rstrip("/") + "/about/"
    await page.goto(about_url, wait_until="domcontentloaded")
    await _human_delay(3, 5)

    # Scroll to load lazy content.
    await page.evaluate("window.scrollBy(0, 600)")
    await _human_delay(1, 2)

    html = await page.content()
    soup = BeautifulSoup(html, "html.parser")
    page_text = soup.get_text(separator="\n")

    # Extract structured data from the page text.
    details = await page.evaluate(
        """() => {
            const text = document.body.innerText || '';
            const lines = text.split('\\n').map(l => l.trim()).filter(Boolean);

            let name = '';
            let description = '';
            let members = '';
            let privacy = '';
            let postsPerDay = '';

            // The group name is usually in an h1.
            const h1 = document.querySelector('h1');
            if (h1) name = h1.innerText.trim();

            // Look for description, member count, activity.
            let capturing = false;
            const descLines = [];
            for (const line of lines) {
                if (/member/i.test(line) && /\\d/.test(line) && !members) {
                    members = line;
                }
                if (/public|private/i.test(line) && !privacy) {
                    privacy = /public/i.test(line) ? 'Public' : 'Private';
                }
                if (/posts? (a|per) day/i.test(line) || /new posts?.*day/i.test(line)) {
                    postsPerDay = line;
                }
            }

            // Try to grab the about/description section.
            const aboutSection = document.querySelectorAll('div[style*="webkit-line-clamp"], div.x1heor9g, span[dir="auto"]');
            const descTexts = [];
            aboutSection.forEach(el => {
                const t = el.innerText.trim();
                if (t.length > 40 && t.length < 3000) {
                    descTexts.push(t);
                }
            });
            description = descTexts.sort((a, b) => b.length - a.length)[0] || '';

            return { name, description, members, privacy, postsPerDay };
        }"""
    )

    result = {
        "name": details.get("name", ""),
        "description": details.get("description", ""),
        "members": details.get("members", ""),
        "privacy": details.get("privacy", ""),
        "posts_per_day": details.get("postsPerDay", ""),
        "url": group_url,
    }

    # Update collected groups with enriched data.
    for g in _collected_groups:
        if g["url"].rstrip("/") == group_url.rstrip("/"):
            g.update(result)
            break
    else:
        result["query"] = "direct lookup"
        _collected_groups.append(result)

    return json.dumps(result, indent=2)


# ---------------------------------------------------------------------------
# Tool: export_results_to_markdown
# ---------------------------------------------------------------------------
@mcp.tool()
async def export_results_to_markdown() -> str:
    """Export all collected group data as a Markdown table.

    Returns:
        A Markdown-formatted table summarizing every group found so far.
    """
    if not _collected_groups:
        return "No groups collected yet. Run `search_fb_groups` first."

    lines = [
        "# Facebook Groups — UT Austin Subletting Research",
        "",
        "| # | Group Name | Members | Privacy | Search Query | URL |",
        "|---|-----------|---------|---------|-------------|-----|",
    ]

    for i, g in enumerate(_collected_groups, 1):
        name = g.get("name", "—").replace("|", "\\|")
        members = g.get("members", "—")
        privacy = g.get("privacy", "—")
        query = g.get("query", "—")
        url = g.get("url", "")
        lines.append(f"| {i} | {name} | {members} | {privacy} | {query} | {url} |")

    lines.append("")
    lines.append(f"*{len(_collected_groups)} groups collected.*")

    md = "\n".join(lines)

    # Also write to disk.
    out_path = Path(__file__).parent / "results.md"
    out_path.write_text(md, encoding="utf-8")

    return md


# ---------------------------------------------------------------------------
# Tool: close_browser
# ---------------------------------------------------------------------------
@mcp.tool()
async def close_browser() -> str:
    """Close the browser and clean up resources."""
    global _browser, _context, _page, _playwright_instance

    if _context:
        await _context.close()
    if _playwright_instance:
        await _playwright_instance.stop()

    _browser = None
    _context = None
    _page = None
    _playwright_instance = None

    return "Browser closed."


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    mcp.run()
