"""
main.py - Interactive CLI for the Twitch Social Media Scraper v7.0

MODES:
  GQL (default):  Uses Twitch GraphQL API. No browser needed.
                  Works on Termux, Raspberry Pi, any device.
                  ~30MB RAM, 100x faster than browser mode.
                  v7.0: Async concurrent extraction (10-20x faster)
  Browser:        Uses Selenium + Chrome. Fallback if GQL fails.
                  Requires Chrome/ChromeDriver installed.

COMMAND MAP:
  link <URL>       Extract all streamer links from a Twitch category
  link menu        Pick from popular categories
  scrape           Extract social media links (async concurrent)
  scrape 20        Process first 20 only
  save             Save to Google Sheets
  save MySheet     Save to specific sheet tab
  export           Save CSV + JSON locally
  parallel         Scrape multiple categories at once
  status           Show current progress
  resume           Load previously saved progress
  clear            Clear all collected data
  clear sheet      Clear Google Sheet
  mode             Switch between GQL / Browser mode
  help             Show all commands
  exit             Quit

WORKFLOW:
  twitch> link https://www.twitch.tv/directory/category/just-chatting
          -> Fetches ALL streamer links via API (instant, no scrolling)
  twitch> scrape
          -> Extracts social media for each streamer (async, 15 concurrent)
  twitch> save
          -> Writes all data to Google Sheets
"""

import argparse
import logging
import os
import sys
import time
import json
import csv
import random
from datetime import datetime

from config import (
    SPREADSHEET_ID, BASE_DIR, POPULAR_CATEGORIES,
    DEFAULT_THREADS, MAX_THREADS, CSV_BACKUP_DIR,
    BETWEEN_STREAMERS_DELAY, DELAY_JITTER,
)
from sheets import write_results, clear_worksheet
from state import load_state, save_state, clear_state, list_states

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────

def setup_logging(verbose: bool = False, log_to_file: bool = True):
    """Configure console + optional file logging."""
    # Force UTF-8 on Windows to prevent encoding errors with non-ASCII
    import io
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')

    level = logging.DEBUG if verbose else logging.INFO
    # Use a UTF-8 stream handler
    console = logging.StreamHandler(
        io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    )
    handlers = [console]

    if log_to_file:
        log_dir = os.path.join(BASE_DIR, "logs")
        os.makedirs(log_dir, exist_ok=True)
        log_file = os.path.join(
            log_dir,
            f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log",
        )
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        handlers.append(fh)

    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
    )


# ─────────────────────────────────────────────
# Session State
# ─────────────────────────────────────────────

class Session:
    """
    Holds all data between interactive commands.

    When you run 'link', streamer list is stored here.
    When you run 'scrape', social media results are stored here.
    When you run 'save', data is written to Google Sheets.
    """
    def __init__(self):
        self.category_url = ""
        self.category_name = ""
        self.streamers = []             # From 'link' command
        self.social_links = []          # From 'scrape' command
        self.scraped_usernames = set()  # Already processed
        self.sheet_name = "Sheet1"
        self.spreadsheet_id = SPREADSHEET_ID
        self.mode = "gql"               # "gql" or "browser"

    def reset(self):
        self.category_url = ""
        self.category_name = ""
        self.streamers = []
        self.social_links = []
        self.scraped_usernames = set()

    def summary(self) -> str:
        return (
            f"\n  Mode            : {self.mode.upper()}"
            f"\n  Category        : {self.category_name or '(none)'}"
            f"\n  Streamers found : {len(self.streamers)}"
            f"\n  Already scraped : {len(self.scraped_usernames)}"
            f"\n  Remaining       : {max(0, len(self.streamers) - len(self.scraped_usernames))}"
            f"\n  Social links    : {len(self.social_links)}"
            f"\n  Sheet           : {self.sheet_name}"
        )


# ─────────────────────────────────────────────
# Banner & Command Map
# ─────────────────────────────────────────────

COMMAND_MAP = """
╔══════════════════════════════════════════════════════════════╗
║                   📋  COMMAND REFERENCE                      ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  ⚡ QUICK START (just 1 command!):                           ║
║  ─────────────────────────────────────────────────────────── ║
║    run <URL>          Scrape a category & save automatically ║
║    run menu           Pick from popular categories           ║
║                                                              ║
║    Example:                                                  ║
║      twitch> run https://twitch.tv/directory/category/valorant║
║                                                              ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  🔧 STEP-BY-STEP (more control):                            ║
║  ─────────────────────────────────────────────────────────── ║
║    Step 1 ➜  link <URL>      Fetch all live streamers        ║
║              link menu       Browse popular categories       ║
║                                                              ║
║    Step 2 ➜  scrape          Extract social links (async!)   ║
║              scrape <N>      Process only first N streamers  ║
║                                                              ║
║    Step 3 ➜  save            Write results to Google Sheets  ║
║              save <name>     Write to a specific sheet tab   ║
║              export          Save as CSV + JSON locally      ║
║                                                              ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  📊 GOOGLE SHEETS:                                           ║
║  ─────────────────────────────────────────────────────────── ║
║    retrieve              View saved links from the sheet     ║
║    retrieve <N>          Show last N entries                 ║
║    retrieve all          Show everything                     ║
║    comment               Add a note to any row               ║
║                                                              ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  🚀 ADVANCED:                                                ║
║  ─────────────────────────────────────────────────────────── ║
║    parallel              Scrape multiple categories at once  ║
║    mode                  Cycle: GQL → Helix → Hybrid → Browser║
║    mode <name>           Switch directly (gql/helix/browser) ║
║                                                              ║
║  📡 DATA COLLECTION:                                         ║
║  ─────────────────────────────────────────────────────────── ║
║    chat <channel>        Monitor live chat (IRC, anonymous)  ║
║    chat <channel> <secs> Collect for N seconds, then export  ║
║    integrity             Check/refresh GQL integrity token   ║
║                                                              ║
║  💾 SESSION:                                                  ║
║  ─────────────────────────────────────────────────────────── ║
║    status                Show current session progress       ║
║    resume                Restore previously saved progress   ║
║    clear                 Reset all collected data            ║
║    clear sheet           Wipe a Google Sheet tab             ║
║    clear state           Delete all saved progress files     ║
║                                                              ║
║  ℹ️  GENERAL:                                                 ║
║  ─────────────────────────────────────────────────────────── ║
║    help                  Show this command reference         ║
║    exit                  Quit the program                    ║
║                                                              ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  💡 TIPS:                                                     ║
║    • You can paste any Twitch category URL or just a name    ║
║    • Ctrl+C during scraping saves your progress              ║
║    • Use 'resume' next time to continue where you left off   ║
║    • Type 'mode' to see all extraction engine options        ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
"""


def print_banner():
    # Ensure UTF-8 output for box-drawing characters on Windows
    import io
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    print("""
╔══════════════════════════════════════════════════════════════╗
║                                                              ║
║       ████████╗██╗    ██╗██╗████████╗ ██████╗██╗  ██╗        ║
║       ╚══██╔══╝██║    ██║██║╚══██╔══╝██╔════╝██║  ██║        ║
║          ██║   ██║ █╗ ██║██║   ██║   ██║     ███████║        ║
║          ██║   ██║███╗██║██║   ██║   ██║     ██╔══██║        ║
║          ██║   ╚███╔███╔╝██║   ██║   ╚██████╗██║  ██║        ║
║          ╚═╝    ╚══╝╚══╝ ╚═╝   ╚═╝    ╚═════╝╚═╝  ╚═╝        ║
║                                                              ║
║             Social Media Scraper  v7.0                       ║
║                                                              ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║   ✅ Zero API Cost      ✅ No Browser Required               ║
║   ✅ No Limits          ✅ Async Engine (15 concurrent)      ║
║   ✅ ~30MB RAM          ✅ Termux / Raspberry Pi ready       ║
║                                                              ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║   🚀 QUICK START:                                            ║
║     1. twitch> link menu          (pick a category)          ║
║     2. twitch> scrape             (extract social links)     ║
║     3. twitch> save               (write to Google Sheets)   ║
║                                                              ║
║   ⚡ OR ONE COMMAND:                                         ║
║     twitch> run menu              (does all 3 steps!)        ║
║                                                              ║
║   Type 'help' for the full command reference.                ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
""")


# ─────────────────────────────────────────────
# Command: link
# ─────────────────────────────────────────────

def cmd_link(session: Session, args: str):
    """
    Extract all streamer links from a Twitch category.
    Uses GQL API (instant) or Browser mode (Selenium scroll).
    """
    url = args.strip()

    # Interactive menu
    if url.lower() == "menu" or not url:
        print()
        print("  +--------------------------------------------------+")
        print("  |           SELECT A CATEGORY                       |")
        print("  +--------------------------------------------------+")
        for i, (name, cat_url) in enumerate(POPULAR_CATEGORIES, 1):
            print(f"  |   [{i:>2}]  {name:<41}|")
        print("  |                                                  |")
        print("  |   [ 0]  Enter custom URL or category name        |")
        print("  +--------------------------------------------------+")
        choice = input("\n  Your choice: ").strip()

        if choice == "0":
            url = input("  Enter URL or category name: ").strip()
        else:
            try:
                idx = int(choice) - 1
                if 0 <= idx < len(POPULAR_CATEGORIES):
                    url = POPULAR_CATEGORIES[idx][1]
                    print(f"\n  >> Selected: {POPULAR_CATEGORIES[idx][0]}")
                else:
                    print("  [!] Invalid selection. Pick 1-10 or 0 for custom.")
                    return
            except ValueError:
                print("  [!] Invalid selection. Pick 1-10 or 0 for custom.")
                return

    if not url:
        print("  [!] No URL provided.")
        return

    session.category_url = url
    session.streamers = []
    session.social_links = []

    # ── API MODE (gql / helix / hybrid) ──
    if session.mode in ("gql", "helix", "hybrid"):
        from gql import get_all_streams, parse_category_slug

        slug = parse_category_slug(url)
        session.category_name = slug.replace("-", " ").title()

        mode_label = {
            "gql": "GQL Fan-Out (no browser, no limits)",
            "helix": "Helix REST API (official, unlimited)",
            "hybrid": "Hybrid (GQL + Helix combined)",
        }.get(session.mode, "GQL Fan-Out")

        print(f"\n  Mode: {mode_label}")
        print(f"  Category: {session.category_name}")
        print(f"  Fetching ALL live streamers...\n")

        try:
            if session.mode == "helix":
                from gql import get_all_streams_helix
                streamers = get_all_streams_helix(url, max_streamers=None)
            elif session.mode == "hybrid":
                from gql import get_all_streams_hybrid
                streamers = get_all_streams_hybrid(url, max_streamers=None)
            else:
                streamers = get_all_streams(url, max_streamers=None)

            session.streamers = [s["login"] for s in streamers]

            print(f"\n  [OK] DONE! Found {len(session.streamers)} streamers.")
            if streamers:
                top3 = streamers[:3]
                print(f"  Top viewers: {', '.join(f'{s['display_name']} ({s['viewers']})' for s in top3)}")
            print(f"\n  Next: type 'scrape' to extract social media links.")
            print(f"  Or: type 'scrape 20' to process only the first 20.\n")

        except Exception as e:
            logger.error(f"Extraction error: {e}")
            print(f"  [!] Error: {e}")
            print(f"  Tip: type 'mode' to switch extraction mode.\n")

    # ── BROWSER MODE ──
    else:
        from scraper import create_driver, get_streamers_from_category

        if not url.startswith("http"):
            url = f"https://www.twitch.tv/directory/category/{url}"
            session.category_url = url

        session.category_name = url.rstrip("/").split("/")[-1].replace("-", " ").title()

        print(f"\n  Mode: Browser (Selenium)")
        print(f"  Category: {session.category_name}")
        print(f"  Scrolling to load ALL streamers...\n")

        driver = None
        try:
            driver = create_driver(headless=True)
            streamers = get_streamers_from_category(driver, url, max_streamers=None)
            session.streamers = streamers

            print(f"\n  [OK] DONE! Found {len(streamers)} streamers.")
            print(f"  Next: type 'scrape' to extract social media links.\n")
        except Exception as e:
            logger.error(f"Browser error: {e}")
            print(f"  [!] Error: {e}")
        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass


# ─────────────────────────────────────────────
# Command: scrape
# ─────────────────────────────────────────────

def cmd_scrape(session: Session, args: str):
    """
    Visit each streamer and extract social media links.
    GQL mode: Async concurrent extraction (v7.0) — 10-20x faster.
    Browser mode: Opens About page in Selenium.
    """
    if not session.streamers:
        print("  [!] No streamers loaded. Run 'link <URL>' first.")
        return

    # Parse max count
    max_count = None
    if args.strip():
        try:
            max_count = int(args.strip())
        except ValueError:
            print(f"  [!] Invalid number: {args}")
            return

    remaining = [u for u in session.streamers if u not in session.scraped_usernames]
    if max_count:
        remaining = remaining[:max_count]

    if not remaining:
        print("  All streamers already scraped!")
        print("  Type 'save' to write to Sheets, or 'clear' to start fresh.")
        return

    total = len(remaining)
    print(f"\n  Processing {total} streamers ({session.mode.upper()} mode)...")
    print(f"  Press Ctrl+C to stop (progress is saved)\n")

    start_time = time.time()

    # ── GQL MODE (async v7.0) ──
    if session.mode == "gql":
        from gql import async_batch_social_links

        def _progress_callback(username, links, index, total_count):
            """Print progress for each streamer as it completes."""
            for link in links:
                session.social_links.append({
                    "username": username,
                    "platform": link["platform"],
                    "url": link["url"],
                })
            session.scraped_usernames.add(username)

            if links:
                platforms = set(l["platform"] for l in links)
                print(
                    f"  [{index}/{total_count}] {username} -> "
                    f"{len(links)} links ({', '.join(sorted(platforms))})"
                )
            else:
                print(f"  [{index}/{total_count}] {username} -> no social links")

        try:
            print(f"  Engine: Async Concurrent (batch={5}, concurrency=15)")
            print(f"  Speed: ~200-300 streamers/minute\n")

            results = async_batch_social_links(
                logins=remaining,
                callback=_progress_callback,
            )
        except KeyboardInterrupt:
            print(f"\n\n  Interrupted! Progress saved.")
        except Exception as e:
            logger.error(f"Async scrape error: {e}")
            print(f"  [!] Error: {e}")

    # ── BROWSER MODE ──
    else:
        from scraper import create_driver, get_social_links
        from thermal import ThermalManager
        from config import (
            THERMAL_BASE_DELAY, THERMAL_MIN_DELAY, THERMAL_MAX_DELAY,
            THERMAL_COOLDOWN_PAUSE, THERMAL_WINDOW_SIZE,
            BROWSER_RESTART_THRESHOLD,
        )

        thermal = ThermalManager(
            base_delay=THERMAL_BASE_DELAY,
            min_delay=THERMAL_MIN_DELAY,
            max_delay=THERMAL_MAX_DELAY,
            cooldown_pause=THERMAL_COOLDOWN_PAUSE,
            window_size=THERMAL_WINDOW_SIZE,
        )

        driver = None
        try:
            driver = create_driver(headless=True)

            for i, username in enumerate(remaining, 1):
                thermal.check_and_cooldown()

                if i > 1 and (i - 1) % BROWSER_RESTART_THRESHOLD == 0:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    time.sleep(2)
                    driver = create_driver(headless=True)

                try:
                    links = get_social_links(driver, username, thermal=thermal)

                    for link in links:
                        session.social_links.append({
                            "username": username,
                            "platform": link["platform"],
                            "url": link["url"],
                        })

                    session.scraped_usernames.add(username)

                    if links:
                        platforms = set(l["platform"] for l in links)
                        print(
                            f"  [{i}/{total}] {username} -> "
                            f"{len(links)} links ({', '.join(sorted(platforms))})"
                        )
                    else:
                        print(f"  [{i}/{total}] {username} -> no social links")

                except KeyboardInterrupt:
                    print(f"\n\n  Interrupted at {i}/{total}!")
                    break
                except Exception as e:
                    print(f"  [{i}/{total}] {username} -> ERROR: {e}")

                if i < total:
                    delay = thermal.get_delay() + random.uniform(0, DELAY_JITTER)
                    time.sleep(delay)

        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass

    elapsed = time.time() - start_time
    minutes = int(elapsed // 60)
    seconds = int(elapsed % 60)

    # Calculate speed
    scraped_count = len(session.scraped_usernames)
    speed = scraped_count / elapsed if elapsed > 0 else 0

    # Save progress
    save_state(
        category_url=session.category_url,
        sheet_name=session.sheet_name,
        scraped_usernames=session.scraped_usernames,
        total_found=len(session.social_links),
    )

    print(f"\n  [OK] DONE! {len(session.social_links)} social links "
          f"from {len(session.scraped_usernames)} streamers.")
    print(f"  Time: {minutes}m {seconds}s ({speed:.1f} streamers/sec)")
    print(f"\n  Next: type 'save' to write to Google Sheets.")
    print(f"  Or: type 'export' for local CSV + JSON.\n")


# ─────────────────────────────────────────────
# Command: save
# ─────────────────────────────────────────────

def cmd_save(session: Session, args: str):
    """Save collected social media links to Google Sheets."""
    if not session.social_links:
        print("  [!] No social links to save. Run 'link' then 'scrape' first.")
        return

    sheet_name = args.strip() if args.strip() else session.sheet_name
    session.sheet_name = sheet_name

    # Filter out "Other" and "Skip" links
    data = [
        r for r in session.social_links
        if r.get("platform") not in ("Other", "Skip")
    ]

    print(f"\n  Writing {len(data)} links to Google Sheets...")
    print(f"  Sheet: '{sheet_name}'")
    print(f"  Spreadsheet: {session.spreadsheet_id}\n")

    try:
        rows_written = write_results(
            spreadsheet_id=session.spreadsheet_id,
            sheet_name=sheet_name,
            data=data,
            category=session.category_name,
            deduplicate=True,
        )
        print(f"  [OK] DONE! {rows_written} rows written to '{sheet_name}'.")
        print(f"  (Duplicates automatically skipped)\n")
    except Exception as e:
        logger.error(f"Save error: {e}")
        print(f"  [!] Error: {e}")
        print(f"  Tip: Share the sheet with the service account email.\n")


# ─────────────────────────────────────────────
# Command: export
# ─────────────────────────────────────────────

def cmd_export(session: Session, args: str):
    """Save results to local CSV + JSON files."""
    if not session.social_links:
        print("  [!] No data to export.")
        return

    os.makedirs(CSV_BACKUP_DIR, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    cat_safe = session.category_name.replace(" ", "_")

    # CSV
    csv_path = os.path.join(CSV_BACKUP_DIR, f"{cat_safe}_{timestamp}.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["username", "platform", "url"])
        writer.writeheader()
        writer.writerows(session.social_links)

    # JSON
    json_path = os.path.join(CSV_BACKUP_DIR, f"{cat_safe}_{timestamp}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "category": session.category_name,
            "scraped_at": timestamp,
            "total_results": len(session.social_links),
            "results": session.social_links,
        }, f, indent=2, ensure_ascii=False)

    print(f"\n  [OK] CSV: {csv_path} ({len(session.social_links)} rows)")
    print(f"  [OK] JSON: {json_path}\n")


# ─────────────────────────────────────────────
# Command: parallel
# ─────────────────────────────────────────────

def cmd_parallel(session: Session, args: str):
    """Run multiple categories in parallel."""
    if session.mode == "gql":
        _parallel_gql(session, args)
    else:
        _parallel_browser(session, args)


def _parallel_gql(session: Session, args: str):
    """GQL parallel: process categories with async concurrent extraction."""
    from gql import get_all_streams, async_batch_social_links

    max_cats = min(int(args.strip()) if args.strip().isdigit() else 5, MAX_THREADS)

    print()
    print("  +--------------------------------------------------+")
    print(f"  |  SELECT UP TO {max_cats} CATEGORIES                       |")
    print("  +--------------------------------------------------+")
    for i, (name, _) in enumerate(POPULAR_CATEGORIES, 1):
        print(f"  |   [{i:>2}]  {name:<41}|")
    print("  |                                                  |")
    print("  |   [ 0]  Enter custom URL(s)                      |")
    print("  +--------------------------------------------------+")

    raw = input(f"\n  Your choices (e.g. '1 3 5'): ").strip()
    if not raw:
        return

    categories = []
    for token in raw.replace(",", " ").split():
        if token == "0":
            while len(categories) < max_cats:
                url = input("    URL: ").strip()
                if not url:
                    break
                name = url.rstrip("/").split("/")[-1].replace("-", " ").title()
                categories.append((name, url))
        else:
            try:
                idx = int(token) - 1
                if 0 <= idx < len(POPULAR_CATEGORIES):
                    categories.append(POPULAR_CATEGORIES[idx])
            except ValueError:
                pass

    if not categories:
        return

    total_links = 0
    total_streamers = 0
    start = time.time()

    for cat_name, cat_url in categories:
        print(f"\n  {'='*50}")
        print(f"  Category: {cat_name}")
        print(f"  {'='*50}\n")

        streamers = get_all_streams(cat_url, max_streamers=None)
        print(f"  Found {len(streamers)} streamers. Scraping with async engine...\n")

        logins = [s["login"] for s in streamers]
        results = []

        def _progress(username, links, index, total_count):
            for link in links:
                results.append({
                    "username": username,
                    "platform": link["platform"],
                    "url": link["url"],
                })
            if links:
                print(f"  [{index}/{total_count}] {username} -> {len(links)} links")
            else:
                print(f"  [{index}/{total_count}] {username} -> no links")

        async_batch_social_links(logins=logins, callback=_progress)

        # Save to sheets
        if results:
            filtered = [r for r in results if r.get("platform") not in ("Other", "Skip")]
            try:
                rows = write_results(
                    spreadsheet_id=session.spreadsheet_id,
                    sheet_name=cat_name,
                    data=filtered,
                    category=cat_name,
                    deduplicate=True,
                )
                print(f"\n  [OK] {rows} rows saved to sheet '{cat_name}'")
            except Exception as e:
                print(f"\n  [!] Sheet error: {e}")

        total_links += len(results)
        total_streamers += len(streamers)

    elapsed = time.time() - start
    print(f"\n  {'='*50}")
    print(f"  PARALLEL COMPLETE")
    print(f"  Categories: {len(categories)}")
    print(f"  Streamers: {total_streamers}")
    print(f"  Social links: {total_links}")
    print(f"  Time: {int(elapsed // 60)}m {int(elapsed % 60)}s")
    print(f"  {'='*50}\n")


def _parallel_browser(session: Session, args: str):
    """Browser parallel mode using ThreadManager."""
    from threads import ThreadManager

    max_picks = min(int(args.strip()) if args.strip().isdigit() else DEFAULT_THREADS, MAX_THREADS)

    print()
    print("  +--------------------------------------------------+")
    print(f"  |  SELECT UP TO {max_picks} CATEGORIES                       |")
    print("  +--------------------------------------------------+")
    for i, (name, _) in enumerate(POPULAR_CATEGORIES, 1):
        print(f"  |   [{i:>2}]  {name:<41}|")
    print("  |                                                  |")
    print("  |   [ 0]  Enter custom URL(s)                      |")
    print("  +--------------------------------------------------+")

    raw = input(f"\n  Your choices (e.g. '1 3 5'): ").strip()
    if not raw:
        return

    categories = []
    for token in raw.replace(",", " ").split():
        if token == "0":
            while len(categories) < max_picks:
                url = input("    URL: ").strip()
                if not url:
                    break
                name = url.rstrip("/").split("/")[-1].replace("-", " ").title()
                categories.append((name, url))
        else:
            try:
                idx = int(token) - 1
                if 0 <= idx < len(POPULAR_CATEGORIES):
                    categories.append(POPULAR_CATEGORIES[idx])
            except ValueError:
                pass

    if not categories:
        return

    manager = ThreadManager(
        categories=categories,
        headless=True,
        spreadsheet_id=session.spreadsheet_id,
        sheet_per_category=True,
        deduplicate=True,
    )
    manager.start_all()
    print(f"\n{manager.get_summary()}\n")


# ─────────────────────────────────────────────
# Command: mode
# ─────────────────────────────────────────────

def cmd_mode(session: Session, args: str):
    """Switch between extraction modes: gql, helix, hybrid, browser."""
    from gql import helix_available

    arg = args.strip().lower()

    if arg in ("gql", "api", "graphql"):
        session.mode = "gql"
    elif arg in ("helix", "official", "rest"):
        session.mode = "helix"
    elif arg in ("hybrid", "both", "max"):
        session.mode = "hybrid"
    elif arg in ("browser", "selenium", "chrome"):
        session.mode = "browser"
    else:
        # Cycle: gql -> helix -> hybrid -> browser -> gql
        cycle = ["gql", "helix", "hybrid", "browser"]
        idx = cycle.index(session.mode) if session.mode in cycle else 0
        session.mode = cycle[(idx + 1) % len(cycle)]

    has_helix = helix_available()

    print()
    print("  +--------------------------------------------------+")
    if session.mode == "gql":
        print("  |  MODE: GQL (Multi-Strategy Fan-Out)              |")
        print("  +--------------------------------------------------+")
        print("  |  - Zero cost, no registration needed             |")
        print("  |  - 3 sorts x 39 languages = 700+ streamers      |")
        print("  |  - ~30MB RAM, works on Termux                    |")
        print("  |  - No browser, no integrity check issues         |")
    elif session.mode == "helix":
        print("  |  MODE: HELIX (Official Twitch REST API)          |")
        print("  +--------------------------------------------------+")
        print("  |  - TRUE unlimited pagination (no cap)            |")
        print("  |  - Official API, fully compliant                 |")
        print("  |  - Requires free registration at dev.twitch.tv   |")
        if has_helix:
            print("  |  - [OK] Credentials configured                  |")
        else:
            print("  |  - [!] Not configured. Set env vars:            |")
            print("  |    TWITCH_CLIENT_ID=your_id                     |")
            print("  |    TWITCH_CLIENT_SECRET=your_secret             |")
    elif session.mode == "hybrid":
        print("  |  MODE: HYBRID (GQL + Helix Combined)             |")
        print("  +--------------------------------------------------+")
        print("  |  - GQL fan-out first, then Helix fills gaps      |")
        print("  |  - Maximum possible coverage                     |")
        if has_helix:
            print("  |  - [OK] Helix credentials configured            |")
        else:
            print("  |  - [!] Helix not configured (GQL-only)          |")
    else:
        print("  |  MODE: BROWSER (Selenium + Chrome)               |")
        print("  +--------------------------------------------------+")
        print("  |  - Requires Chrome + ChromeDriver installed      |")
        print("  |  - Deeper panel extraction (~500MB RAM)          |")
        print("  |  - Fallback if GQL is blocked                    |")
    print("  +--------------------------------------------------+")
    print(f"\n  Type 'mode' to cycle, or 'mode gql/helix/hybrid/browser'.\n")


# ─────────────────────────────────────────────
# Other Commands
# ─────────────────────────────────────────────

def cmd_status(session: Session, args: str):
    print(session.summary())
    print()


def cmd_resume(session: Session, args: str):
    states = list_states()
    if not states:
        print("  No saved progress found.\n")
        return

    print(f"\n  Saved progress:\n")
    for i, s in enumerate(states, 1):
        cat = s["category"].split("/")[-1]
        print(f"    {i}. {cat} - {s['count']} streamers - {s['last_updated']}")

    choice = input(f"\n  Load which? (number): ").strip()
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(states):
            state = states[idx]
            session.category_url = state["category"]
            session.category_name = (
                state["category"].rstrip("/").split("/")[-1].replace("-", " ").title()
            )
            full = load_state(state["category"], session.sheet_name)
            if full:
                session.scraped_usernames = full["scraped_usernames"]

            print(f"\n  [OK] Loaded: {session.category_name}")
            print(f"  {len(session.scraped_usernames)} streamers already done.")
            print(f"  Run 'link {session.category_url}' then 'scrape' to continue.\n")
    except (ValueError, IndexError):
        print("  Invalid input.")


def cmd_clear(session: Session, args: str):
    if args.strip().lower() == "sheet":
        sheet = input("  Sheet name to clear (Sheet1): ").strip() or "Sheet1"
        try:
            clear_worksheet(session.spreadsheet_id, sheet)
            print(f"  [OK] Cleared '{sheet}'\n")
        except Exception as e:
            print(f"  [!] Error: {e}\n")
    elif args.strip().lower() == "state":
        clear_state()
        print("  [OK] All saved progress deleted.\n")
    else:
        session.reset()
        print("  [OK] Session cleared.\n")


# ---------------------------------------------
# Command: run (one-step: link + scrape + save)
# ---------------------------------------------

def cmd_run(session: Session, args: str):
    """
    One-step command: provide a link, automatically extract streamers,
    scrape all social media, and save to Google Sheets.
    No manual steps required.
    """
    # Parse optional sheet name: "run URL SheetName"
    parts = args.strip().split()
    url_arg = parts[0] if parts else ""
    sheet_arg = parts[1] if len(parts) > 1 else ""

    # Step 1: Link
    print("\n  [1/3] Extracting streamer links...\n")
    cmd_link(session, url_arg)

    if not session.streamers:
        print("  [!] No streamers found. Aborting.\n")
        return

    # Step 2: Scrape
    print("\n  [2/3] Scraping social media links...\n")
    cmd_scrape(session, "")

    if not session.social_links:
        print("  [!] No social links found. Aborting.\n")
        return

    # Step 3: Save
    print("\n  [3/3] Saving to Google Sheets...\n")
    cmd_save(session, sheet_arg)

    print("  ============================================")
    print(f"  ALL DONE! {len(session.social_links)} links scraped and saved.")
    print("  ============================================")
    print(f"\n  Ready for next command. Type 'run <URL>' to process another category.")
    print(f"  Or type 'retrieve' to view saved links from the sheet.\n")


# ---------------------------------------------
# Command: retrieve (read links from sheet)
# ---------------------------------------------

def cmd_retrieve(session: Session, args: str):
    """
    Read and display links stored in the Google Sheet.
    Usage:
      retrieve          Show last 20 entries
      retrieve 50       Show last 50 entries
      retrieve all      Show all entries
    """
    from sheets import get_existing_data

    limit = 20
    if args.strip().lower() == "all":
        limit = None
    elif args.strip().isdigit():
        limit = int(args.strip())

    sheet_name = session.sheet_name

    print(f"\n  Retrieving links from sheet '{sheet_name}'...\n")

    try:
        rows = get_existing_data(session.spreadsheet_id, sheet_name)

        if not rows:
            print("  Sheet is empty. Run 'run <URL>' to start collecting.\n")
            return

        # Show header
        if rows:
            header = rows[0] if isinstance(rows[0], list) else None
            data_rows = rows[1:] if header else rows
        else:
            data_rows = []

        # Apply limit (show most recent)
        if limit and len(data_rows) > limit:
            data_rows = data_rows[-limit:]
            print(f"  Showing last {limit} of {len(rows) - 1} total entries:\n")
        else:
            print(f"  Total entries: {len(data_rows)}\n")

        # Print as formatted table
        print(f"  {'#':>4}  {'Username':<20} {'Platform':<15} {'URL'}")
        print(f"  {'─'*4}  {'─'*20} {'─'*15} {'─'*40}")

        for i, row in enumerate(data_rows, 1):
            if len(row) >= 3:
                username = str(row[0])[:20]
                platform = str(row[1])[:15]
                url = str(row[2])
                print(f"  {i:>4}  {username:<20} {platform:<15} {url}")

        print(f"\n  Total: {len(data_rows)} entries shown.")
        print(f"  Type 'comment' to add suggestions to any link.\n")

    except Exception as e:
        print(f"  [!] Error reading sheet: {e}\n")


# ---------------------------------------------
# Command: comment (add notes to sheet rows)
# ---------------------------------------------

def cmd_comment(session: Session, args: str):
    """
    Add a comment/suggestion to a link in the Google Sheet.
    Adds a 'Notes' column if it doesn't exist.
    """
    from sheets import authenticate, get_spreadsheet

    sheet_name = session.sheet_name

    try:
        client = authenticate()
        spreadsheet = get_spreadsheet(client, session.spreadsheet_id)
        worksheet = spreadsheet.worksheet(sheet_name)
        all_data = worksheet.get_all_values()

        if len(all_data) < 2:
            print("  Sheet is empty. Nothing to comment on.\n")
            return

        header = all_data[0]

        # Add 'Notes' column if it doesn't exist
        notes_col = None
        for i, h in enumerate(header):
            if h.lower() in ("notes", "comments", "suggestions"):
                notes_col = i + 1  # 1-indexed
                break

        if notes_col is None:
            notes_col = len(header) + 1
            worksheet.update_cell(1, notes_col, "Notes")
            print(f"  Added 'Notes' column to sheet.\n")

        # Show recent entries for reference
        data_rows = all_data[1:]
        show = data_rows[-10:] if len(data_rows) > 10 else data_rows
        start_idx = len(data_rows) - len(show) + 1

        print(f"\n  Recent entries in '{sheet_name}':\n")
        for i, row in enumerate(show, start_idx):
            username = row[0] if row else "?"
            platform = row[1] if len(row) > 1 else ""
            note = row[notes_col - 1] if len(row) >= notes_col else ""
            marker = f" [note: {note}]" if note else ""
            print(f"    {i}. {username} - {platform}{marker}")

        # Get user input
        row_num = input(f"\n  Enter row number to comment on: ").strip()
        if not row_num.isdigit():
            print("  [!] Invalid row number.\n")
            return

        row_idx = int(row_num)
        if row_idx < 1 or row_idx > len(data_rows):
            print(f"  [!] Row must be between 1 and {len(data_rows)}.\n")
            return

        comment_text = input("  Your comment/suggestion: ").strip()
        if not comment_text:
            print("  [!] No comment entered.\n")
            return

        # Write comment (row_idx + 1 because row 1 is header)
        worksheet.update_cell(row_idx + 1, notes_col, comment_text)

        target_row = data_rows[row_idx - 1]
        username = target_row[0] if target_row else "?"
        print(f"\n  [OK] Comment added to row {row_idx} ({username}): \"{comment_text}\"\n")
        print(f"  Type 'comment' again to add more, or 'retrieve' to view all.\n")

    except Exception as e:
        print(f"  [!] Error: {e}\n")


# ─────────────────────────────────────────────
# Command Registry
# ─────────────────────────────────────────────

# ─────────────────────────────────────────────
# Command: chat (IRC)
# ─────────────────────────────────────────────

def cmd_chat(session: Session, args: str):
    """
    Monitor a Twitch channel's live chat using anonymous IRC.
    No account or API key required.

    Usage:
      chat <channel>          Monitor chat live (Ctrl+C to stop)
      chat <channel> <secs>   Collect for N seconds, then export
    """
    parts = args.strip().split()
    if not parts:
        print("\n  Usage: chat <channel> [seconds]")
        print("  Example: chat xqc 60\n")
        return

    channel = parts[0].lower().lstrip("#")
    duration = 0  # 0 = forever until Ctrl+C
    if len(parts) > 1:
        try:
            duration = int(parts[1])
        except ValueError:
            print(f"  [!] Invalid duration: {parts[1]}")
            return

    print(f"\n  +{'─' * 50}+")
    print(f"  |  📡 IRC CHAT MONITOR                             |")
    print(f"  +{'─' * 50}+")
    print(f"  |  Channel:  #{channel:<40}|")
    print(f"  |  Duration: {'Forever (Ctrl+C to stop)' if duration == 0 else f'{duration} seconds':<40}|")
    print(f"  |  Mode:     Anonymous (justinfan, read-only)       |")
    print(f"  +{'─' * 50}+\n")

    try:
        from irc import TwitchIRC

        with TwitchIRC() as irc:
            irc.join(channel)

            msg_count = 0
            messages = []

            print("  Listening for messages...\n")

            for msg in irc.listen(duration=duration):
                msg_count += 1

                # Format badges
                badge_str = ""
                if "broadcaster" in msg.get("badge_list", []):
                    badge_str = "🔴 "
                elif "moderator" in msg.get("badge_list", []):
                    badge_str = "🟢 "
                elif "vip" in msg.get("badge_list", []):
                    badge_str = "💎 "
                elif "subscriber" in msg.get("badge_list", []):
                    badge_str = "⭐ "

                display = msg.get("display_name", msg["username"])
                print(f"  {badge_str}{display}: {msg['text']}")
                messages.append(msg)

            # Export collected messages
            if messages:
                print(f"\n  ┌{'─' * 45}┐")
                print(f"  │  Collected {msg_count} messages from #{channel}")
                print(f"  │  Unique users: {len(set(m['username'] for m in messages))}")
                print(f"  └{'─' * 45}┘")

                csv_path = TwitchIRC.export_csv(messages)
                json_path = TwitchIRC.export_json(messages)
                if csv_path:
                    print(f"  CSV:  {csv_path}")
                if json_path:
                    print(f"  JSON: {json_path}")
            else:
                print("\n  No messages received.")

    except ImportError:
        print("  [!] IRC module not found. Ensure irc.py is in the project folder.")
    except Exception as e:
        print(f"  [!] Chat error: {e}")

    print()


# ─────────────────────────────────────────────
# Command: integrity
# ─────────────────────────────────────────────

def cmd_integrity(session: Session, args: str):
    """Check/refresh the GQL integrity token."""
    print("\n  Checking GQL integrity token...")

    try:
        from gql import _acquire_integrity_token, _integrity_token, _integrity_expiry

        token = _acquire_integrity_token()
        if token:
            expiry_str = time.strftime("%H:%M:%S", time.localtime(_integrity_expiry))
            print(f"  [OK] Token acquired (expires at {expiry_str})")
            print(f"  Token: {token[:40]}...")
        else:
            print("  [!] Could not acquire integrity token.")
            print("      This is normal — fan-out strategy doesn't need it.")
    except Exception as e:
        print(f"  [!] Error: {e}")
    print()


COMMANDS = {
    "run": cmd_run,
    "link": cmd_link,
    "scrape": cmd_scrape,
    "save": cmd_save,
    "export": cmd_export,
    "retrieve": cmd_retrieve,
    "comment": cmd_comment,
    "parallel": cmd_parallel,
    "status": cmd_status,
    "mode": cmd_mode,
    "resume": cmd_resume,
    "clear": cmd_clear,
    "chat": cmd_chat,
    "integrity": cmd_integrity,
}


# ─────────────────────────────────────────────
# Main Loop
# ─────────────────────────────────────────────

def main():
    """Entry point: interactive CLI or legacy flags."""
    setup_logging()
    print_banner()

    session = Session()

    # Legacy CLI compatibility
    if len(sys.argv) > 1:
        _handle_legacy_args(session)
        return

    # Interactive mode
    print(COMMAND_MAP)

    while True:
        try:
            raw = input("  twitch> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n  Goodbye!\n")
            break

        if not raw:
            continue

        parts = raw.split(None, 1)
        cmd = parts[0].lower()
        cmd_args = parts[1] if len(parts) > 1 else ""

        if cmd in ("exit", "quit", "q"):
            print("\n  Goodbye!\n")
            break
        elif cmd == "help":
            print(COMMAND_MAP)
        elif cmd in COMMANDS:
            COMMANDS[cmd](session, cmd_args)
        else:
            print(f"  [!] Unknown: '{cmd}'. Type 'help' for commands.\n")


def _handle_legacy_args(session: Session):
    """Handle old-style CLI arguments (backward compatible)."""
    parser = argparse.ArgumentParser(description="Twitch Scraper v7.0")
    parser.add_argument("--category", "-c", type=str)
    parser.add_argument("--categories", "-C", type=str)
    parser.add_argument("--max", "-m", type=int, default=None)
    parser.add_argument("--sheet", "-s", type=str, default="Sheet1")
    parser.add_argument("--parallel", "-P", action="store_true")
    parser.add_argument("--threads", type=int, default=DEFAULT_THREADS)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--clear", action="store_true")
    parser.add_argument("--clear-state", action="store_true")
    parser.add_argument("--list-states", action="store_true")
    parser.add_argument("--browser", action="store_true", help="Use Selenium instead of GQL")
    parser.add_argument("--no-dedup", action="store_true")
    parser.add_argument("--include-other", action="store_true")
    parser.add_argument("--verbose", "-v", action="store_true")
    parser.add_argument("--spreadsheet-id", type=str, default=SPREADSHEET_ID)
    parser.add_argument("--no-log-file", action="store_true")

    args = parser.parse_args()
    session.sheet_name = args.sheet
    session.spreadsheet_id = args.spreadsheet_id

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    if args.list_states:
        for s in list_states():
            cat = s["category"].split("/")[-1]
            print(f"  {cat}: {s['count']} streamers ({s['last_updated']})")
        return

    if args.clear_state:
        clear_state()
        return

    if args.clear:
        clear_worksheet(args.spreadsheet_id, args.sheet)

    # Get URLs
    urls = []
    if args.category:
        urls.append(args.category)
    elif args.categories:
        with open(args.categories, "r") as f:
            urls = [l.strip() for l in f if l.strip() and not l.startswith("#")]

    if not urls:
        print("  No category. Run without args for interactive mode.")
        return

    # GQL mode (default) or Browser mode
    if not args.browser:
        from gql import scrape_category_gql

        for url in urls:
            cat_name = url.rstrip("/").split("/")[-1].replace("-", " ").title()
            results = scrape_category_gql(url, max_streamers=args.max)

            if results and not args.include_other:
                results = [r for r in results if r.get("platform") not in ("Other", "Skip")]

            if results:
                rows = write_results(
                    spreadsheet_id=args.spreadsheet_id,
                    sheet_name=args.sheet,
                    data=results,
                    category=cat_name,
                    deduplicate=not args.no_dedup,
                )
                print(f"  [OK] {rows} links saved for '{cat_name}'")
    else:
        from scraper import scrape_category

        for url in urls:
            cat_name = url.rstrip("/").split("/")[-1].replace("-", " ").title()
            results = scrape_category(
                category_url=url,
                max_streamers=args.max,
                headless=True,
                sheet_name=args.sheet,
            )
            if results and not args.include_other:
                results = [r for r in results if r.get("platform") != "Other"]
            if results:
                rows = write_results(
                    spreadsheet_id=args.spreadsheet_id,
                    sheet_name=args.sheet,
                    data=results,
                    category=cat_name,
                    deduplicate=not args.no_dedup,
                )
                print(f"  [OK] {rows} links saved for '{cat_name}'")


if __name__ == "__main__":
    main()
