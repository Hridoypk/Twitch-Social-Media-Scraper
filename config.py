"""
config.py - Configuration for the Twitch Social Media Scraper v4.0

All settings are centralized here. Every module reads from this file.

v4.0 CHANGES:
  - SCROLL_COUNT = 0 (UNLIMITED - no scroll cap, stops only on stale content)
  - Added parallel/multi-thread settings
  - Added popular categories menu
  - All limitations removed

TO CUSTOMIZE:
  - Change delays to scrape faster/slower
  - Add new social platforms to SOCIAL_PLATFORMS
  - Add domains to skip in SKIP_DOMAINS
  - Adjust thermal/retry settings if getting blocked
"""

import os

# ─────────────────────────────────────────────
# Paths
# ─────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CREDENTIALS_FILE = os.path.join(BASE_DIR, "credentials.json")

# ─────────────────────────────────────────────
# Google Sheets
# ─────────────────────────────────────────────
SPREADSHEET_ID = "YOUR_GOOGLE_SPREADSHEET_ID_HERE"

# ─────────────────────────────────────────────
# Social Media Platform Patterns
# Maps domain substrings -> friendly platform names.
#
# TO ADD A NEW PLATFORM:
#   Just add: "newsite.com": "NewSite",
# ─────────────────────────────────────────────
SOCIAL_PLATFORMS = {
    # Major social networks
    "twitter.com": "Twitter/X",
    "x.com": "Twitter/X",
    "instagram.com": "Instagram",
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "tiktok.com": "TikTok",
    "facebook.com": "Facebook",
    "fb.gg": "Facebook",
    "reddit.com": "Reddit",
    "snapchat.com": "Snapchat",
    "linkedin.com": "LinkedIn",
    "threads.net": "Threads",
    "bsky.app": "Bluesky",
    "tumblr.com": "Tumblr",
    "pinterest.com": "Pinterest",
    "mastodon.social": "Mastodon",

    # Messaging / Community
    "discord.gg": "Discord",
    "discord.com": "Discord",
    "discordapp.com": "Discord",
    "t.me": "Telegram",
    "telegram.me": "Telegram",

    # Content / Portfolio
    "github.com": "GitHub",
    "gitlab.com": "GitLab",
    "spotify.com": "Spotify",
    "open.spotify.com": "Spotify",
    "soundcloud.com": "SoundCloud",
    "bandcamp.com": "Bandcamp",

    # Link aggregators
    "linktr.ee": "Linktree",
    "beacons.ai": "Beacons",
    "carrd.co": "Carrd",
    "bio.link": "Bio.link",
    "allmylinks.com": "AllMyLinks",
    "solo.to": "Solo.to",
    "hoo.be": "Hoo.be",
    "campsite.bio": "Campsite",
    "withkoji.com": "Koji",
    "snipfeed.co": "Snipfeed",

    # Monetization / Support
    "patreon.com": "Patreon",
    "ko-fi.com": "Ko-fi",
    "buymeacoffee.com": "BuyMeACoffee",
    "cashapp.com": "CashApp",
    "cash.app": "CashApp",
    "paypal.com": "PayPal",
    "paypal.me": "PayPal",
    "venmo.com": "Venmo",
    "throne.com": "Throne",
    "fourthwall.com": "Fourthwall",

    # Streaming tools / merch
    "streamelements.com": "StreamElements",
    "streamlabs.com": "Streamlabs",
    "merch": "Merch",
    "gofundme.com": "GoFundMe",
    "etsy.com": "Etsy",
    "redbubble.com": "Redbubble",

    # Gaming / Other streaming
    "medal.tv": "Medal.tv",
    "kick.com": "Kick",
    "rumble.com": "Rumble",
}

# ─────────────────────────────────────────────
# Domains to SKIP (internal, CDN, tracking)
# ─────────────────────────────────────────────
SKIP_DOMAINS = [
    "twitch.tv",
    "twitchcdn.net",
    "twitchsvc.net",
    "jtvnw.net",
    "ttv.microanalytics.io",
    "amazon.com",
    "amazonaws.com",
    "googletagmanager.com",
    "google-analytics.com",
    "doubleclick.net",
    "googlesyndication.com",
    "gstatic.com",
    "cloudfront.net",
    "ext-twitch.tv",
    "extension-files.twitch.tv",
    "supervisor.ext-twitch.tv",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "w3.org",
    "schema.org",
    "recaptcha.net",
    "sentry.io",
    "newrelic.com",
    "nr-data.net",
    "segment.io",
    "segment.com",
    "apple.com",
    "play.google.com",
    "microsoft.com",
]

# ─────────────────────────────────────────────
# Selenium / Scraping Settings
#
# ALL LIMITATIONS REMOVED:
#   - SCROLL_COUNT = 0 means UNLIMITED scrolling
#   - No streamer cap (--max defaults to all)
#   - No row limit on Google Sheets
# ─────────────────────────────────────────────
HEADLESS = True                  # Run Chrome without visible window
PAGE_LOAD_TIMEOUT = 60           # Seconds to wait for page load
SCROLL_PAUSE_TIME = 5.0          # Seconds to pause between scrolls (base)
SCROLL_LONG_WAIT = 25.0          # Seconds to wait for lazy-loaded batches (20-30s)
SCROLL_COUNT = 0                 # 0 = UNLIMITED (stops only when no new content)
SCROLL_MAX_STALE = 5             # Consecutive stale scrolls before giving up
BETWEEN_STREAMERS_DELAY = 2.0    # Base seconds delay between streamers
DELAY_JITTER = 1.5               # Random jitter added to delay
PANEL_WAIT_TIMEOUT = 12          # Seconds to wait for about-page panels

# ─────────────────────────────────────────────
# Retry / Resilience Settings
# ─────────────────────────────────────────────
MAX_RETRIES = 3                  # Retries per streamer on transient failures
RETRY_BACKOFF = 5                # Base seconds between retries (doubles each time)
BROWSER_RESTART_THRESHOLD = 50   # Restart browser every N streamers (memory cleanup)

# ─────────────────────────────────────────────
# Thermal / Cooldown Settings
# ─────────────────────────────────────────────
THERMAL_BASE_DELAY = 2.0         # Normal delay (seconds)
THERMAL_MIN_DELAY = 1.0          # Fastest delay allowed (seconds)
THERMAL_MAX_DELAY = 15.0         # Slowest delay during cooldown (seconds)
THERMAL_COOLDOWN_PAUSE = 30.0    # Initial cooldown pause (escalates: 30->60->120->240)
THERMAL_WINDOW_SIZE = 20         # Track last N requests for success rate

# ─────────────────────────────────────────────
# Google Sheets API Settings
# ─────────────────────────────────────────────
GSHEETS_BATCH_SIZE = 300         # Rows per batch write
GSHEETS_RETRY_COUNT = 3          # Retries on Sheets API errors
GSHEETS_RETRY_DELAY = 10         # Seconds between Sheets API retries

# ─────────────────────────────────────────────
# Backup Settings
# ─────────────────────────────────────────────
CSV_BACKUP_ENABLED = True        # Save local CSV + JSON backup
CSV_BACKUP_DIR = os.path.join(BASE_DIR, "backups")

# ─────────────────────────────────────────────
# Parallel / Multi-Thread Settings
# ─────────────────────────────────────────────
MAX_THREADS = 5                  # Maximum simultaneous browser sessions (1-5)
DEFAULT_THREADS = 3              # Default if user doesn't specify
STAGGER_DELAY = 10.0             # Seconds between launching each thread
WRITE_QUEUE_FLUSH_INTERVAL = 30  # Seconds between flushing write queue

# ─────────────────────────────────────────────
# Async / Concurrency Settings (v6.0)
# ─────────────────────────────────────────────
ASYNC_CONCURRENCY = 15           # Max concurrent social link requests
ASYNC_BATCH_SIZE = 5             # GQL queries per single HTTP batch request
GQL_RATE_LIMIT_PER_SEC = 30      # Max GQL requests per second
HELIX_RATE_LIMIT_PER_MIN = 800   # Max Helix requests per minute (official limit)
ASYNC_REQUEST_TIMEOUT = 15       # Timeout per async request (seconds)
ASYNC_RETRY_COUNT = 3            # Retries per async request on failure

# ─────────────────────────────────────────────
# Popular Categories (for interactive menu)
# ─────────────────────────────────────────────
POPULAR_CATEGORIES = [
    ("Just Chatting",       "https://www.twitch.tv/directory/category/just-chatting"),
    ("Valorant",            "https://www.twitch.tv/directory/category/valorant"),
    ("Fortnite",            "https://www.twitch.tv/directory/category/fortnite"),
    ("League of Legends",   "https://www.twitch.tv/directory/category/league-of-legends"),
    ("Minecraft",           "https://www.twitch.tv/directory/category/minecraft"),
    ("GTA V",               "https://www.twitch.tv/directory/category/grand-theft-auto-v"),
    ("Call of Duty",        "https://www.twitch.tv/directory/category/call-of-duty-warzone"),
    ("Apex Legends",        "https://www.twitch.tv/directory/category/apex-legends"),
    ("CS2",                 "https://www.twitch.tv/directory/category/counter-strike"),
    ("IRL",                 "https://www.twitch.tv/directory/category/irl"),
]

# ─────────────────────────────────────────────
# IRC Chat Settings (Anonymous Read-Only Mode)
# ─────────────────────────────────────────────
IRC_HOST = "irc.chat.twitch.tv"
IRC_PORT_SSL = 6697                       # SSL encrypted
IRC_PORT_PLAIN = 6667                     # Unencrypted fallback
IRC_WSS_URL = "wss://irc-ws.chat.twitch.tv:443"  # WebSocket fallback
IRC_NICK_PREFIX = "justinfan"             # Anonymous read-only prefix
IRC_CAPABILITIES = [
    "twitch.tv/membership",               # JOIN/PART events
    "twitch.tv/tags",                      # User badges, subscriber tier, timestamps
    "twitch.tv/commands",                  # USERNOTICE, CLEARCHAT, etc.
]
IRC_RECONNECT_DELAY = 5                   # Seconds before reconnecting
IRC_MAX_RECONNECTS = 10                   # Max reconnect attempts
IRC_MESSAGE_BUFFER = 1000                 # Max messages to buffer in memory

# ─────────────────────────────────────────────
# GQL Integrity Token Settings
# ─────────────────────────────────────────────
GQL_INTEGRITY_URL = "https://gql.twitch.tv/integrity"
GQL_INTEGRITY_TTL = 1800                  # Token lifetime: 30 minutes
GQL_DEVICE_ID_KEY = "twitch_device_id"    # Persistent device ID key

# ─────────────────────────────────────────────
# Stealth / Anti-Detection Settings
# ─────────────────────────────────────────────
STEALTH_JITTER_MIN = 0.1                  # Min random delay (seconds)
STEALTH_JITTER_MAX = 0.5                  # Max random delay (seconds)
STEALTH_BACKOFF_BASE = 2.0                # Exponential backoff base
STEALTH_BACKOFF_MAX = 60.0                # Max backoff ceiling (seconds)
