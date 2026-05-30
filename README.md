# Twitch Social Media Scraper v7.0

A production-grade tool for extracting social media links from live Twitch streamers — built for speed, stealth, and scale. No API keys needed. Zero cost. No limits.

> **What does it do?** Point it at any Twitch category (Fortnite, Just Chatting, Valorant...), and it finds every live streamer, visits their profiles, and collects all their social media links — Twitter, Instagram, YouTube, Discord, TikTok, and 90+ more platforms. Results go straight to Google Sheets or local CSV/JSON.

---

## Why This Exists

If you've ever tried to build a creator database, run influencer outreach, or just wanted a list of active streamers with their socials, you know the pain. Twitch doesn't make this easy. There's no "export all streamers" button, and the official API has strict rate limits.

This tool solves that. It uses four independent extraction methods — so if one gets throttled, the others pick up the slack. The result is a scraper that reliably pulls **700–1500+ streamers per category** with their complete social profiles, all without spending a dime.

## Table of Contents

- [Setup Guide](#setup-guide)
- [Google Sheets Setup](#google-sheets-setup)
- [Usage Guide](#usage-guide)
- [Extraction Modes](#extraction-modes)
- [Command Reference](#command-reference)
- [IRC Chat Monitoring](#irc-chat-monitoring)
- [Anti-Detection Stack](#anti-detection-stack)
- [Output Format](#output-format)
- [Configuration](#configuration)
- [Replacing Google Sheets](#replacing-google-sheets)
- [Running on Termux (Android)](#running-on-termux-android)
- [Telegram Bot Integration](#telegram-bot-integration)
- [Legacy CLI Mode](#legacy-cli-mode)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Custom Bot Development](#custom-bot-development)
- [Compliance Note](#compliance-note)

---

## Setup Guide

### Prerequisites

Before you begin, make sure you have:

- **Python 3.10 or higher** — [Download here](https://www.python.org/downloads/)
  - During installation on Windows, check **"Add Python to PATH"**
- **Google Chrome** — Only needed if you plan to use Browser mode (GQL mode doesn't need it)
- **Git** (optional) — For cloning the repository

### Step 1: Clone or Download

```bash
git clone https://github.com/your-username/twitch-scraper.git
cd twitch-scraper
```

Or download the ZIP and extract it to a folder on your computer.

### Step 2: Install Dependencies

Open a terminal in the project folder and run:

```bash
pip install -r requirements.txt
```

This installs everything the scraper needs: `selenium`, `gspread`, `aiohttp`, `aiolimiter`, `websockets`, and `requests`.

### Step 3: Set Up Google Sheets (Detailed Below)

Follow the [Google Sheets Setup](#google-sheets-setup) section to connect your own spreadsheet.

### Step 4: Run the Scraper

```bash
python main.py
```

You'll see the interactive CLI. Type `help` to see all commands, or jump straight in:

```
twitch> run menu
```

---

## Google Sheets Setup

This section walks you through connecting your **own** Google Sheet to the scraper. There are two parts: creating a service account and linking your spreadsheet.

### Part A: Create a Google Service Account (One-Time Setup)

If you already have a `credentials.json` file, skip to [Part B](#part-b-connect-your-spreadsheet).

1. **Go to Google Cloud Console**: https://console.cloud.google.com/
2. **Create a new project** (or select an existing one)
   - Click the project dropdown at the top → **"New Project"**
   - Name it anything (e.g., `twitch-scraper`) → **Create**
3. **Enable the Google Sheets API**:
   - Go to **APIs & Services → Library**
   - Search for **"Google Sheets API"** → Click it → **Enable**
4. **Enable the Google Drive API**:
   - Search for **"Google Drive API"** → Click it → **Enable**
5. **Create a Service Account**:
   - Go to **APIs & Services → Credentials**
   - Click **"+ CREATE CREDENTIALS"** → **"Service account"**
   - Name it anything (e.g., `scraper`) → **Create and continue**
   - Skip the optional role/access steps → **Done**
6. **Download the credentials JSON file**:
   - Click on the service account you just created
   - Go to the **"Keys"** tab → **"Add Key"** → **"Create new key"**
   - Choose **JSON** → **Create**
   - A `.json` file downloads to your computer
7. **Move the file into the project folder** and rename it to `credentials.json`:
   ```
   twitch-scraper/
   ├── credentials.json    ← place it here
   ├── main.py
   ├── config.py
   └── ...
   ```

### Part B: Connect Your Spreadsheet

1. **Create a new Google Spreadsheet** (or use an existing one):
   - Go to https://sheets.google.com → **Blank spreadsheet**

2. **Share the spreadsheet with your service account**:
   - Open `credentials.json` in a text editor
   - Find the `"client_email"` field — it looks like: `something@your-project.iam.gserviceaccount.com`
   - In your Google Sheet, click **Share** → Paste that email → Set to **Editor** → **Send**

   > **Example:** If your `credentials.json` has `"client_email": "scraper@my-project-123.iam.gserviceaccount.com"`, share the sheet with that exact email.

3. **Copy your Spreadsheet ID** from the URL:
   ```
   https://docs.google.com/spreadsheets/d/1aBcDeFgHiJkLmNoPqRsTuVwXyZ_0123456789/edit
                                          ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
                                          This is your Spreadsheet ID
   ```

4. **Update `config.py`** with your Spreadsheet ID:
   ```python
   # Open config.py and find this line:
   SPREADSHEET_ID = "YOUR_GOOGLE_SPREADSHEET_ID_HERE"

   # Replace it with the ID you copied from your URL:
   SPREADSHEET_ID = "1aBcDeFgHiJkLmNoPqRsTuVwXyZ_0123456789"
   ```

5. **Test the connection**:
   ```bash
   python main.py
   twitch> save
   ```
   If you see `"Opened spreadsheet: ..."` in the output, you're connected!

### Replacing an Existing Google Sheet

If you want to switch to a different spreadsheet later:

1. Open `config.py`
2. Change the `SPREADSHEET_ID` value to your new spreadsheet's ID
3. Make sure the new sheet is shared with your service account email
4. Run the scraper — it will automatically create headers in the new sheet

---

## Usage Guide

Here's a complete walkthrough of every workflow, with real examples.

### Workflow 1: Full Auto (Easiest)

The `run` command does everything in one step — finds streamers, scrapes their socials, and saves to Google Sheets:

```
twitch> run https://www.twitch.tv/directory/category/fortnite
```

Or pick from popular categories:

```
twitch> run menu
```

You'll see a numbered list:
```
  1. Just Chatting
  2. Valorant
  3. Fortnite
  ...
  Pick a number: 3
```

The scraper then:
1. Finds all live Fortnite streamers (700+ with GQL mode)
2. Visits each profile to extract social links
3. Writes everything to Google Sheets
4. Saves a local backup to `backups/`

### Workflow 2: Step-by-Step (More Control)

If you want to inspect results between steps:

```
# Step 1: Fetch streamers
twitch> link https://www.twitch.tv/directory/category/just-chatting

# Check how many were found
twitch> status

# Step 2: Scrape social links (all of them)
twitch> scrape

# Or just the first 20 to test
twitch> scrape 20

# Step 3: Save to Google Sheets
twitch> save

# Or save to a specific tab name
twitch> save JustChatting

# Or export locally (no Google Sheets needed)
twitch> export
```

### Workflow 3: Multiple Categories at Once

```
twitch> parallel
```

This launches parallel scraping. You'll be prompted for URLs and thread count (up to 5 simultaneous categories).

### Workflow 4: Switch Extraction Mode

```
# See current mode
twitch> mode

# Switch to a specific mode
twitch> mode gql
twitch> mode browser
twitch> mode helix
twitch> mode hybrid
```

**When to use each mode:**
- **`gql`** — Default. Works without a browser. Best for most users.
- **`browser`** — When you want to verify results visually, or GQL is down.
- **`helix`** — If you have Twitch Developer credentials (800 req/min).
- **`hybrid`** — Maximum coverage. Runs GQL first, then fills gaps with Helix.

### Workflow 5: Resume After a Crash

If the scraper crashes or you close it mid-run:

```
twitch> resume
```

This loads your saved progress and continues from where you left off. Progress is auto-saved in the `state/` folder.

### Workflow 6: Clear Data and Start Fresh

```
# Clear in-memory data (keeps sheet data)
twitch> clear

# Clear a Google Sheet tab
twitch> clear sheet

# Delete all saved state files
twitch> clear state
```

### Workflow 7: Monitor Live Chat

```
# Watch chat live (press Ctrl+C to stop)
twitch> chat xqc

# Collect 60 seconds of chat, then auto-export
twitch> chat pokimane 60
```

Chat messages are exported to `backups/` as CSV + JSON with full metadata (badges, subscriber info, timestamps).

### Workflow 8: Check Integrity Token

```
twitch> integrity
```

This shows whether the GQL integrity token is active and when it expires. Useful for debugging if GQL mode stops finding results.

---

## Extraction Modes

One of the things that sets this scraper apart is its multi-engine architecture. You can switch between four extraction modes depending on your needs:

| Mode | Speed | Setup | Coverage | Best For |
|------|-------|-------|----------|----------|
| **GQL** (default) | ⚡ 32 ch/sec | Zero | 700–1500+ | Daily use |
| **Helix** | Fast | Free registration | Unlimited pagination | Official API users |
| **Hybrid** | ⚡ Fast | Env vars | Maximum | Complete coverage |
| **Browser** | Slower | Chrome installed | Deep panels | Fallback |

### GQL Mode (Recommended)

The default mode uses Twitch's private GraphQL API — the same endpoint that powers their website. No browser, no API key, no registration. It works by sending fan-out queries across multiple sort orders and language tags, which bypasses Twitch's pagination limits entirely.

**v7.0 addition:** GQL now acquires a Client-Integrity token from Twitch's `/integrity` endpoint. This unlocks cursor-based pagination that was previously blocked, making extraction even more thorough.

```
twitch> mode gql
twitch> run https://www.twitch.tv/directory/category/fortnite
```

### Helix Mode (Official API)

If you have a Twitch Developer account, you can use the official Helix API for unlimited cursor pagination at 800 requests/minute.

**Setup:**
1. Register at https://dev.twitch.tv/console/apps
2. Create an application → Copy your Client ID and Client Secret
3. Set environment variables:
   ```bash
   # Windows (PowerShell)
   $env:TWITCH_CLIENT_ID = "your_client_id"
   $env:TWITCH_CLIENT_SECRET = "your_client_secret"

   # Linux/macOS
   export TWITCH_CLIENT_ID="your_client_id"
   export TWITCH_CLIENT_SECRET="your_client_secret"
   ```
4. Run with Helix mode:
   ```
   twitch> mode helix
   twitch> run menu
   ```

### Browser Mode

When GQL isn't enough — or when you need to verify results visually — Browser mode launches a headless Chrome instance with a full stealth stack: matched User-Agent, viewport, platform, and vendor strings across 25 browser identities.

**v7.0 addition:** Browser mode now uses a three-tier extraction strategy:
1. **Network Interception** — Reads Twitch's internal state objects (`__twilight_store__`, `__RELAY_STORE__`, `__NEXT_DATA__`) and React fiber props
2. **Fetch API Fan-Out** — Injects JavaScript that calls Twitch's GQL endpoint directly from within the browser context (3 sort orders × 15 languages = 45 queries)
3. **Multi-Strategy Scrolling** — Keyboard navigation, IntersectionObserver sentinel triggering, and classic scrollTo as a fallback

---

## Command Reference

### One-Command Shortcut
```
twitch> run <URL>            Scrape a category and save automatically
twitch> run menu             Pick from popular categories
```

### Step-by-Step
```
twitch> link <URL>           Step 1: Fetch all live streamers
twitch> link menu            Browse popular categories
twitch> scrape               Step 2: Extract social links (async)
twitch> scrape <N>           Process only first N streamers
twitch> save                 Step 3: Write results to Google Sheets
twitch> save <name>          Write to a specific sheet tab
twitch> export               Save as CSV + JSON locally
```

### Data Collection
```
twitch> chat <channel>       Monitor live chat (IRC, anonymous)
twitch> chat <channel> <N>   Collect for N seconds, then export
twitch> integrity            Check/refresh GQL integrity token
```

### Google Sheets
```
twitch> retrieve             View saved links from the sheet
twitch> retrieve <N>         Show last N entries
twitch> retrieve all         Show everything
twitch> comment              Add a note to any row
```

### Advanced
```
twitch> parallel             Scrape multiple categories at once
twitch> mode                 Cycle: GQL → Helix → Hybrid → Browser
twitch> mode <name>          Switch directly (gql/helix/hybrid/browser)
```

### Session
```
twitch> status               Show current session progress
twitch> resume               Restore previously saved progress
twitch> clear                Reset all collected data
twitch> clear sheet          Wipe a Google Sheet tab
twitch> clear state          Delete all saved progress files
```

### General
```
twitch> help                 Show the command reference
twitch> exit                 Quit the program
```

---

## IRC Chat Monitoring

New in v7.0 — the scraper includes a real-time Twitch chat ingestion module. It connects to Twitch's IRC backend using anonymous `justinfan` authentication, which means you don't need an account or API key.

```
twitch> chat xqc 30
```

This collects 30 seconds of chat messages from xqc's channel, parses IRCv3 tags (badges, subscriber tiers, timestamps), and exports to CSV + JSON in the `backups/` folder. You can also run it indefinitely with just `chat xqc` and press Ctrl+C to stop.

**What gets captured:**
- Username, display name, user ID
- Message text and emotes
- Badges (broadcaster 🔴, moderator 🟢, VIP 💎, subscriber ⭐)
- Subscriber tier and months
- Millisecond-precision timestamps

---

## Anti-Detection Stack

Twitch actively detects and blocks automated scrapers. This tool uses several layers of evasion:

- **Matched Browser Identities** — 25 identity sets where the User-Agent, viewport, platform, vendor, and screen dimensions all match consistently
- **Stealth JavaScript Injection** — Hides `navigator.webdriver`, fakes hardware concurrency, device memory, plugins, and Chrome runtime objects
- **Stealth GQL Headers** — Every request includes a persistent `X-Device-Id`, randomized `Client-Session-Id`, and `Client-Request-Id`
- **Integrity Tokens** — Acquires Paseto v4 tokens from Twitch's `/integrity` endpoint
- **Thermal Management** — Adaptive delays with jitter (never fixed intervals)
- **Circuit Breaker** — Stops after 10 consecutive failures to prevent IP issues

---

## Output Format

### Google Sheets

| Username | Platform | URL | Scraped At | Category |
|----------|----------|-----|------------|----------|
| `ninja` | `Twitter/X` | `https://twitter.com/Ninja` | `2026-05-30 09:37:33` | `Fortnite` |
| `ninja` | `YouTube` | `https://youtube.com/ninja` | `2026-05-30 09:37:33` | `Fortnite` |
| `ninja` | `Instagram` | `https://instagram.com/ninja` | `2026-05-30 09:37:33` | `Fortnite` |

### Local Backup

Every scrape automatically saves to `backups/` in both CSV and JSON formats.

---

## Project Structure

```
main.py           Interactive CLI + legacy flags (entry point)
gql.py            GQL/Helix/Hybrid extraction engine
scraper.py        Browser automation + multi-strategy scroll
irc.py            Twitch IRC chat ingestion (anonymous)
config.py         All configuration settings
sheets.py         Google Sheets read/write
threads.py        Parallel multi-category manager
useragents.py     25 matched browser identity sets
thermal.py        Adaptive speed management
state.py          Crash recovery + progress persistence
credentials.json  Google service account key (you provide this)
```

---

## Configuration

All settings live in `config.py`. The defaults are tuned for optimal performance, but here are the key settings you might want to change:

```python
# ─── Google Sheets ───
SPREADSHEET_ID = "YOUR_SPREADSHEET_ID"   # Your Google Sheet ID

# ─── Scroll settings (Browser mode) ───
SCROLL_COUNT = 0              # 0 = unlimited (stop only on stale content)
SCROLL_PAUSE_TIME = 5.0       # Base pause between scrolls

# ─── Async engine (GQL mode) ───
ASYNC_CONCURRENCY = 15        # Concurrent social link requests
GQL_RATE_LIMIT_PER_SEC = 30   # Max GQL requests per second

# ─── Helix API (optional) ───
# Set these environment variables for Helix/Hybrid mode:
# TWITCH_CLIENT_ID=your_client_id
# TWITCH_CLIENT_SECRET=your_client_secret

# ─── Thermal / Speed ───
THERMAL_BASE_DELAY = 2.0      # Normal delay between requests
THERMAL_COOLDOWN_PAUSE = 30.0 # Cooldown on rate limit detection
```

---

## Legacy CLI Mode

The original command-line interface still works for scripting and automation:

```bash
python main.py -c URL                             # Single category
python main.py -c URL --max 50                    # Limit to 50 streamers
python main.py -C urls.txt                        # Multiple categories from file
python main.py -C urls.txt --parallel --threads 5 # Parallel scraping
python main.py -c URL --resume                    # Resume from last run
python main.py --clear --sheet "Sheet1"           # Clear a sheet
```

---

## Troubleshooting

### "Failed to authenticate with Google Sheets"
- Make sure `credentials.json` is in the project folder (same folder as `main.py`)
- Verify the file is valid JSON (open it in a text editor, it should start with `{`)
- Check that Google Sheets API and Google Drive API are both enabled in your Google Cloud project

### "Spreadsheet not found"
- Double-check the `SPREADSHEET_ID` in `config.py`
- Make sure you shared the spreadsheet with your service account email (Editor access)
- The email is in `credentials.json` under `"client_email"`

### "Only 49 streamers found" (Browser mode)
- This was a known issue fixed in v7.0 — the scraper now always scrolls AND uses fan-out queries
- Make sure you're running the latest code

### "GQL rate limited"
- The scraper automatically handles rate limits with backoff
- If it happens frequently, try reducing `GQL_RATE_LIMIT_PER_SEC` in `config.py`
- Use `twitch> integrity` to check your integrity token status

### "Chrome not found" (Browser mode)
- Install Google Chrome from https://www.google.com/chrome/
- The scraper auto-downloads ChromeDriver via `webdriver-manager`
- If you're on Linux/Termux, use GQL mode instead (`twitch> mode gql`)

### "No social links found for a streamer"
- Some streamers don't have social links in their About panel — this is normal
- The scraper only extracts voluntarily published links

---

## FAQ

**Q: Do I need a Twitch account?**
No. GQL mode, Browser mode, and IRC chat all work without any Twitch account.

**Q: Do I need a Twitch API key?**
No. Only Helix/Hybrid mode requires API credentials (free registration at dev.twitch.tv). GQL mode uses Twitch's public Client-ID.

**Q: Can I use my own Google Sheet?**
Yes! See [Google Sheets Setup](#google-sheets-setup) — just change the `SPREADSHEET_ID` in `config.py` and share the sheet with your service account.

**Q: How many streamers can it find?**
Typically **700–1500+** per category with GQL mode. Popular categories like "Just Chatting" can yield 2000+.

**Q: Does it work on mobile / Termux?**
Yes. GQL mode runs on Termux and Raspberry Pi (~30MB RAM). Browser mode requires Chrome.

**Q: Will I get banned from Twitch?**
The scraper uses stealth headers, jittered delays, and integrity tokens to minimize detection risk. However, excessive or aggressive scraping could trigger temporary rate limits.

**Q: Can I scrape offline streamers?**
No. The scraper only finds currently live streamers in a category. Offline channels would need a different approach (e.g., Helix search endpoint).

**Q: How do I add a new social platform?**
Open `config.py` and add your domain to the `SOCIAL_PLATFORMS` dictionary:
```python
SOCIAL_PLATFORMS = {
    # Add your platform:
    "newsite.com": "NewSite",
}
```

---

## Replacing Google Sheets

Google Sheets works great out of the box, but you may want to use a different storage backend — for example, if you're running on a server, need offline storage, or want to push data directly to a database. Here's how to replace it.

### Option 1: Local-Only Mode (No Google Account Needed)

If you don't want to use Google Sheets at all, you can use the `export` command instead of `save`:

```
twitch> link menu
twitch> scrape
twitch> export
```

This saves results as **CSV + JSON** in the `backups/` folder. No Google account, no API keys, no internet connection required for the save step.

### Option 2: Replace with SQLite Database

For a lightweight, serverless database that works everywhere (including Termux), create a custom `storage.py`:

```python
# storage.py — SQLite replacement for Google Sheets
import sqlite3
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "twitch_data.db")

def init_db():
    """Create the database and table if they don't exist."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS social_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            platform TEXT NOT NULL,
            url TEXT NOT NULL,
            scraped_at TEXT NOT NULL,
            category TEXT DEFAULT '',
            UNIQUE(username, platform, url)
        )
    """)
    conn.commit()
    conn.close()

def save_results(data: list[dict], category: str = ""):
    """Save scraped results to SQLite (auto-deduplicates)."""
    init_db()
    conn = sqlite3.connect(DB_PATH)
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    inserted = 0

    for item in data:
        try:
            conn.execute(
                "INSERT OR IGNORE INTO social_links "
                "(username, platform, url, scraped_at, category) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    item.get("username", ""),
                    item.get("platform", ""),
                    item.get("url", ""),
                    timestamp,
                    category,
                ),
            )
            inserted += 1
        except sqlite3.Error:
            continue

    conn.commit()
    conn.close()
    print(f"  Saved {inserted} rows to {DB_PATH}")
    return inserted

def get_all_results():
    """Read all saved results."""
    init_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.execute("SELECT * FROM social_links ORDER BY id DESC")
    rows = cursor.fetchall()
    conn.close()
    return rows
```

Then in `main.py`, import and call `save_results()` wherever `write_results()` is used:

```python
# In your save command handler:
from storage import save_results
save_results(session.results, category=session.category_name)
```

### Option 3: Replace with MongoDB / PostgreSQL / MySQL

For production-scale deployments, replace the `sheets.py` module with your preferred database driver:

| Database | Python Library | Connection Example |
|----------|---------------|-------------------|
| MongoDB | `pymongo` | `client = MongoClient("mongodb://localhost:27017")` |
| PostgreSQL | `psycopg2` | `conn = psycopg2.connect(host="localhost", dbname="twitch")` |
| MySQL | `mysql-connector` | `conn = mysql.connector.connect(host="localhost", database="twitch")` |
| Supabase | `supabase-py` | `client = create_client(url, key)` |

The key function to replace is `write_results()` in `sheets.py`. It receives a `list[dict]` where each dict has: `username`, `platform`, `url`.

### Option 4: Push to Telegram Bot

See the [Telegram Bot Integration](#telegram-bot-integration) section below for sending results directly to a Telegram channel.

---

## Running on Termux (Android)

This scraper runs on Termux (Android terminal), making it possible to scrape from your phone. Here's the complete setup:

### Step 1: Install Termux

Download Termux from [F-Droid](https://f-droid.org/en/packages/com.termux/) (not Google Play — the Play Store version is outdated).

### Step 2: Install Python and Dependencies

```bash
# Update packages
pkg update && pkg upgrade

# Install Python and required tools
pkg install python git openssl

# Clone the project
git clone https://github.com/your-username/twitch-scraper.git
cd twitch-scraper

# Install Python packages
pip install -r requirements.txt
```

### Step 3: Fix Termux-Specific Issues

Termux doesn't have Chrome, so **use GQL mode** (the default — no browser needed):

```bash
python main.py
twitch> mode gql
twitch> run menu
```

> **Note:** Browser mode (`mode browser`) won't work on Termux because there's no Chrome. GQL mode works perfectly with ~30MB RAM.

### Step 4: Run in the Background

To keep the scraper running even when Termux is minimized:

```bash
# Install termux-services
pkg install termux-services

# Run with nohup (keeps running after closing Termux)
nohup python main.py -c "https://www.twitch.tv/directory/category/fortnite" &

# Or use tmux for a persistent terminal session
pkg install tmux
tmux new -s scraper
python main.py
# Press Ctrl+B, then D to detach
# Reattach later with: tmux attach -t scraper
```

### Step 5: Automate with Cron (Optional)

To run the scraper on a schedule:

```bash
# Install cronie
pkg install cronie termux-services
sv-enable crond

# Edit crontab
crontab -e

# Add a job (runs every 6 hours):
0 */6 * * * cd /data/data/com.termux/files/home/twitch-scraper && python main.py -c "https://www.twitch.tv/directory/category/fortnite" >> /data/data/com.termux/files/home/scraper.log 2>&1
```

### Termux Bot Script

Here's a complete Termux bot script that scrapes and saves automatically:

```bash
#!/data/data/com.termux/files/usr/bin/bash
# termux_bot.sh — Automated Twitch scraper for Termux

PROJECT_DIR="$HOME/twitch-scraper"
LOG_FILE="$HOME/scraper_$(date +%Y%m%d).log"

echo "[$(date)] Starting Twitch scraper..." >> "$LOG_FILE"

cd "$PROJECT_DIR" || exit 1

# Run scraper for multiple categories
for category in "fortnite" "just-chatting" "valorant"; do
    echo "[$(date)] Scraping: $category" >> "$LOG_FILE"
    python main.py -c "https://www.twitch.tv/directory/category/$category" \
        >> "$LOG_FILE" 2>&1
    sleep 30  # Pause between categories
done

echo "[$(date)] Scraping complete." >> "$LOG_FILE"

# Optional: Send notification
termux-notification \
    --title "Twitch Scraper" \
    --content "Scraping complete. Check $LOG_FILE for details."
```

Make it executable and run:

```bash
chmod +x termux_bot.sh
./termux_bot.sh
```

---

## Telegram Bot Integration

Want to receive scraped results directly in Telegram? Here's how to build a Telegram bot that sends results to your chat or channel.

### Step 1: Create a Telegram Bot

1. Open Telegram and search for **@BotFather**
2. Send `/newbot`
3. Choose a name (e.g., `Twitch Scraper Bot`)
4. Choose a username (e.g., `my_twitch_scraper_bot`)
5. BotFather gives you a **Bot Token** — save it:
   ```
   Bot Token: 7123456789:AAHxyz-YOUR_BOT_TOKEN_HERE
   ```

### Step 2: Get Your Chat ID

1. Start a conversation with your new bot (send `/start`)
2. Visit this URL in your browser (replace `YOUR_TOKEN`):
   ```
   https://api.telegram.org/botYOUR_TOKEN/getUpdates
   ```
3. Find `"chat":{"id":123456789}` — that number is your **Chat ID**

### Step 3: Create the Telegram Integration

Create a `telegram_bot.py` file in your project:

```python
"""
telegram_bot.py — Send Twitch scraping results to Telegram.

Usage:
  from telegram_bot import send_results
  send_results(data, category="Fortnite")
"""

import requests
import time

# ─── Configuration ───
BOT_TOKEN = "YOUR_BOT_TOKEN_HERE"           # From @BotFather
CHAT_ID = "YOUR_CHAT_ID_HERE"               # Your chat or channel ID
TELEGRAM_API = f"https://api.telegram.org/bot{BOT_TOKEN}"


def send_message(text: str, parse_mode: str = "HTML") -> bool:
    """Send a message to your Telegram chat."""
    try:
        resp = requests.post(
            f"{TELEGRAM_API}/sendMessage",
            json={
                "chat_id": CHAT_ID,
                "text": text,
                "parse_mode": parse_mode,
                "disable_web_page_preview": True,
            },
            timeout=10,
        )
        return resp.status_code == 200
    except Exception as e:
        print(f"  Telegram error: {e}")
        return False


def send_results(data: list[dict], category: str = ""):
    """
    Format and send scraped results to Telegram.

    Sends results in batches (Telegram has a 4096 character limit).
    """
    if not data:
        send_message("⚠️ No results to send.")
        return

    # Summary header
    unique_users = len(set(item.get("username", "") for item in data))
    header = (
        f"📡 <b>Twitch Scraper Results</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📂 Category: <b>{category}</b>\n"
        f"👤 Streamers: <b>{unique_users}</b>\n"
        f"🔗 Links found: <b>{len(data)}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
    )
    send_message(header)

    # Send results in chunks
    chunk = ""
    for item in data:
        line = (
            f"👤 <b>{item.get('username', 'N/A')}</b>\n"
            f"   📱 {item.get('platform', 'N/A')}: "
            f"{item.get('url', 'N/A')}\n\n"
        )

        if len(chunk) + len(line) > 3800:  # Leave buffer under 4096 limit
            send_message(chunk)
            chunk = ""
            time.sleep(0.5)  # Avoid Telegram rate limits

        chunk += line

    if chunk:
        send_message(chunk)

    send_message(f"✅ Done! {len(data)} links sent.")


def send_file(filepath: str, caption: str = ""):
    """Send a file (CSV/JSON) to your Telegram chat."""
    try:
        with open(filepath, "rb") as f:
            resp = requests.post(
                f"{TELEGRAM_API}/sendDocument",
                data={"chat_id": CHAT_ID, "caption": caption},
                files={"document": f},
                timeout=30,
            )
        return resp.status_code == 200
    except Exception as e:
        print(f"  Telegram file send error: {e}")
        return False
```

### Step 4: Connect to the Scraper

To automatically send results after scraping, add this to your workflow:

```python
# In main.py or your custom script:
from telegram_bot import send_results, send_file

# After scraping completes:
send_results(session.results, category="Fortnite")

# Or send the backup files:
send_file("backups/Fortnite_20260530.csv", caption="Fortnite scrape results")
```

### Step 5: Full Automation Script

Here's a standalone script that scrapes and sends to Telegram:

```python
# auto_scrape_telegram.py — Fully automated scrape + Telegram push
import sys
sys.stdout.reconfigure(encoding='utf-8')

from gql import get_all_streams, async_batch_social_links
from telegram_bot import send_results, send_message

CATEGORIES = [
    "fortnite",
    "just-chatting",
    "valorant",
]

for category in CATEGORIES:
    send_message(f"🔄 Scraping: {category}...")

    # Step 1: Get streamers
    streamers = get_all_streams(category)
    if not streamers:
        send_message(f"⚠️ No streamers found for {category}")
        continue

    # Step 2: Get social links
    results = async_batch_social_links([s["login"] for s in streamers])

    # Step 3: Send to Telegram
    send_results(results, category=category)

send_message("🏁 All categories complete!")
```

### Telegram Bot on Termux

Combine both guides — run the Telegram bot from your phone:

```bash
# On Termux:
cd ~/twitch-scraper
pip install requests
python auto_scrape_telegram.py
```

Or schedule it with cron to run automatically every few hours.

---

## Custom Bot Development

> **Need a custom bot?** Whether it's a Telegram bot, Discord bot, automated Termux scraper, or a fully hosted solution — get in touch for a tailored build.
>
> 📬 **Contact: [@Blackwolfisme](https://t.me/Blackwolfisme) on Telegram**
>
> What you can request:
> - Custom Telegram bot that scrapes and pushes results automatically
> - Discord bot integration with channel notifications
> - Hosted solution (runs 24/7 on a server, no setup needed)
> - Custom storage backends (MongoDB, PostgreSQL, Supabase)
> - Multi-category scheduled scraping with daily reports
> - Termux automation scripts with push notifications
> - Any custom feature or integration

---

## Requirements

- Python 3.10+
- Google Chrome (only for Browser mode)
- ~30MB RAM (GQL mode), ~200MB (Browser mode)
- Works on Windows, macOS, Linux, Termux, Raspberry Pi

---

## Compliance Note

This tool accesses only publicly visible data — social media links that streamers voluntarily publish on their Twitch profiles. It respects Twitch's `robots.txt` exclusions and implements rate limiting to minimize server load. No authentication is bypassed, no private data is accessed, and no PII beyond publicly shared links is stored.

**Note:** Twitch's Terms of Service (Section 9) prohibits unauthorized automated access to their services. This project is provided for educational purposes. Use responsibly and at your own risk.

---

## License

MIT

