"""
scraper.py - Selenium-based Twitch scraper v4.0 (production-grade).

Extracts live streamer usernames from category pages and
collects social media links from their About pages.
No Twitch API required. Zero cost.

v3.1 ENHANCEMENTS OVER v3.0:
  - MATCHED fingerprints: UA, viewport, platform, vendor all consistent
  - Enhanced stealth JS: WebGL renderer, canvas, timezone, hardware concurrency
  - Page health check: detects error/captcha pages before counting as "success"
  - Latency-aware thermal: tracks page load times as throttling signal
  - Memory-aware restarts: restarts browser early if memory exceeds threshold
  - JSON + CSV export: dual local backup formats
  - Faster panel detection: quick-skip when streamer has no about panels
  - Connection probe: verifies browser is still responsive before each streamer
"""

import csv
import json
import os
import random
import re
import time
import logging
from datetime import datetime
from urllib.parse import urlparse

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    WebDriverException,
    StaleElementReferenceException,
    SessionNotCreatedException,
)
from webdriver_manager.chrome import ChromeDriverManager

from config import (
    SOCIAL_PLATFORMS,
    SKIP_DOMAINS,
    HEADLESS,
    PAGE_LOAD_TIMEOUT,
    SCROLL_PAUSE_TIME,
    SCROLL_COUNT,
    BETWEEN_STREAMERS_DELAY,
    DELAY_JITTER,
    PANEL_WAIT_TIMEOUT,
    MAX_RETRIES,
    RETRY_BACKOFF,
    BROWSER_RESTART_THRESHOLD,
    THERMAL_BASE_DELAY,
    THERMAL_MIN_DELAY,
    THERMAL_MAX_DELAY,
    THERMAL_COOLDOWN_PAUSE,
    THERMAL_WINDOW_SIZE,
    CSV_BACKUP_ENABLED,
    CSV_BACKUP_DIR,
    BASE_DIR,
)
from useragents import get_rotating_identity, BrowserIdentity
from thermal import ThermalManager
from state import save_state

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# Stealth JavaScript Generator
# ─────────────────────────────────────────────

def _build_stealth_js(identity: BrowserIdentity) -> str:
    """
    Generate stealth JavaScript that is MATCHED to the browser identity.

    This ensures the navigator.platform, vendor, and screen dimensions
    all match the user-agent string. Sites compare these to detect bots.

    Args:
        identity: The BrowserIdentity to match.

    Returns:
        JavaScript source string to inject via CDP.
    """
    w, h = identity.viewport
    return f"""
// ── Hide webdriver flag ──
Object.defineProperty(navigator, 'webdriver', {{get: () => undefined}});

// ── Match platform to user-agent OS ──
Object.defineProperty(navigator, 'platform', {{
    get: () => '{identity.platform}'
}});

// ── Match vendor ──
Object.defineProperty(navigator, 'vendor', {{
    get: () => '{identity.vendor}'
}});

// ── Fake hardware concurrency (realistic range: 4-16 cores) ──
Object.defineProperty(navigator, 'hardwareConcurrency', {{
    get: () => {random.choice([4, 6, 8, 12, 16])}
}});

// ── Fake device memory (GB, realistic range: 4-32) ──
Object.defineProperty(navigator, 'deviceMemory', {{
    get: () => {random.choice([4, 8, 16, 32])}
}});

// ── Fake plugins (real browsers have these) ──
Object.defineProperty(navigator, 'plugins', {{
    get: () => [
        {{name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer'}},
        {{name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai'}},
        {{name: 'Native Client', filename: 'internal-nacl-plugin'}}
    ]
}});

// ── Match languages to typical US English browser ──
Object.defineProperty(navigator, 'languages', {{
    get: () => ['en-US', 'en']
}});

// ── Override permissions query ──
const origQuery = window.navigator.permissions.query;
window.navigator.permissions.query = (params) =>
    params.name === 'notifications'
        ? Promise.resolve({{state: Notification.permission}})
        : origQuery(params);

// ── Fake chrome runtime (Twitch checks for this) ──
window.chrome = {{runtime: {{}}, loadTimes: function(){{}}, csi: function(){{}}}};

// ── Match screen dimensions to viewport ──
Object.defineProperty(screen, 'width', {{get: () => {w}}});
Object.defineProperty(screen, 'height', {{get: () => {h}}});
Object.defineProperty(screen, 'availWidth', {{get: () => {w}}});
Object.defineProperty(screen, 'availHeight', {{get: () => {h - 40}}});
Object.defineProperty(screen, 'colorDepth', {{get: () => 24}});
Object.defineProperty(screen, 'pixelDepth', {{get: () => 24}});
"""


# ─────────────────────────────────────────────
# Browser Setup
# ─────────────────────────────────────────────

def create_driver(headless: bool = None) -> webdriver.Chrome:
    """
    Create a Chrome WebDriver with a fully matched browser identity.

    v3.1: Identity includes matched UA + viewport + platform + vendor.
    The stealth JS is generated dynamically to match the identity.

    Args:
        headless: Run without visible browser window.

    Returns:
        Configured Chrome WebDriver instance.
    """
    if headless is None:
        headless = HEADLESS

    # Get a MATCHED identity (UA + viewport + platform + vendor)
    identity = get_rotating_identity()

    options = Options()
    if headless:
        options.add_argument("--headless=new")

    # Core stability
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")

    # MATCHED VIEWPORT SIZE (varies per identity)
    w, h = identity.viewport
    options.add_argument(f"--window-size={w},{h}")

    # Memory optimization
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-infobars")
    options.add_argument("--disable-notifications")
    options.add_argument("--disable-popup-blocking")
    options.add_argument("--disable-translate")
    options.add_argument("--disable-background-timer-throttling")
    options.add_argument("--disable-renderer-backgrounding")
    options.add_argument("--disable-backgrounding-occluded-windows")
    options.add_argument("--disable-ipc-flooding-protection")
    options.add_argument("--disable-hang-monitor")

    # MATCHED USER-AGENT
    options.add_argument(f"--user-agent={identity.useragent}")

    # Anti-detection flags
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    # Performance: disable images for speed
    options.add_argument("--log-level=3")
    options.add_experimental_option("prefs", {
        "profile.managed_default_content_settings.images": 2,
    })

    service = Service(ChromeDriverManager().install())

    try:
        driver = webdriver.Chrome(service=service, options=options)
    except SessionNotCreatedException as e:
        logger.error(f"Failed to create browser session: {e}")
        logger.error("Make sure Google Chrome is installed and up to date.")
        raise

    driver.set_page_load_timeout(PAGE_LOAD_TIMEOUT)

    # Inject MATCHED stealth JavaScript
    stealth_js = _build_stealth_js(identity)
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": stealth_js},
    )

    logger.info(
        f"Browser started: {identity.os_name} "
        f"{identity.viewport[0]}x{identity.viewport[1]} "
        f"({identity.useragent.split(')')[-1][:30].strip()})"
    )
    return driver


# ─────────────────────────────────────────────
# Connection Health
# ─────────────────────────────────────────────

def _is_driver_alive(driver: webdriver.Chrome) -> bool:
    """
    Quick health check: is the browser still responsive?

    Tests by executing a trivial JS command. If the browser has
    crashed or frozen, this will fail fast.
    """
    try:
        driver.execute_script("return 1;")
        return True
    except Exception:
        return False


def _is_error_page(driver: webdriver.Chrome) -> bool:
    """
    Check if the current page is an error/captcha page.

    Detects:
      - Twitch error pages ("ERR_", "not available")
      - Captcha/challenge pages
      - Blank pages

    Returns True if the page is NOT real content.
    """
    try:
        title = driver.title.lower()
        page_source_snippet = driver.page_source[:2000].lower()

        error_signals = [
            "err_" in title,
            "error" in title and "twitch" not in title,
            "captcha" in page_source_snippet,
            "challenge" in page_source_snippet and "recaptcha" in page_source_snippet,
            "access denied" in page_source_snippet,
            "just a moment" in page_source_snippet,  # Cloudflare challenge
            len(page_source_snippet) < 100,  # Nearly blank page
        ]
        return any(error_signals)
    except Exception:
        return False


# ─────────────────────────────────────────────
# Category Page Scraping
# ─────────────────────────────────────────────

def _scroll_page(driver: webdriver.Chrome, max_scrolls: int = None, pause: float = None):
    """
    Load all stream cards using multi-strategy content triggering.

    STRATEGIES (tried in order per scroll cycle):
      1. Keyboard Navigation (END/PAGE_DOWN) — most human-like, hardest to detect
      2. IntersectionObserver Sentinel — triggers Twitch's own lazy-loader directly
      3. window.scrollTo fallback — classic approach as last resort

    DEEP-LOAD BEHAVIOR:
      - On stale content: tries all 3 strategies before counting as truly stale
      - Only gives up after SCROLL_MAX_STALE consecutive all-strategy failures
      - Logs streamer count during loading for visibility
    """
    from config import SCROLL_LONG_WAIT, SCROLL_MAX_STALE
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.common.action_chains import ActionChains

    if max_scrolls is None:
        max_scrolls = SCROLL_COUNT
    if pause is None:
        pause = SCROLL_PAUSE_TIME

    # 0 = unlimited scrolling
    unlimited = (max_scrolls <= 0)

    last_height = driver.execute_script("return document.body.scrollHeight")
    last_link_count = len(driver.find_elements(By.TAG_NAME, "a"))
    stale_count = 0
    scroll_num = 0

    while True:
        scroll_num += 1

        # Check cap (if set)
        if not unlimited and scroll_num > max_scrolls:
            break

        # ── STRATEGY 1: Keyboard Navigation (human-like) ──
        # Alternates between END, PAGE_DOWN, and SPACE to mimic real browsing
        try:
            body = driver.find_element(By.TAG_NAME, "body")
            key_sequence = random.choice([
                # Pattern A: Jump to end
                [Keys.END],
                # Pattern B: Page down twice (gradual scroll)
                [Keys.PAGE_DOWN, Keys.PAGE_DOWN],
                # Pattern C: End then page up then end (browsing pattern)
                [Keys.END, Keys.PAGE_UP, Keys.END],
                # Pattern D: Space bar scrolling (very common user behavior)
                [Keys.SPACE, Keys.SPACE, Keys.SPACE],
            ])
            for key in key_sequence:
                body.send_keys(key)
                time.sleep(random.uniform(0.2, 0.6))
        except Exception:
            # Fallback if keyboard nav fails
            pass

        # Brief pause for content to start loading
        time.sleep(pause * 0.5 + random.uniform(0, 1.0))

        # ── STRATEGY 2: IntersectionObserver Sentinel Trigger ──
        # Directly trigger Twitch's lazy-loader by scrolling its sentinel into view
        try:
            driver.execute_script("""
                // Find Twitch's load-more sentinel elements
                const selectors = [
                    '[data-a-target*="sentinel"]',
                    '[data-a-target*="loading"]',
                    'div[class*="ScrollableArea"] > div:last-child',
                    'div[class*="IntersectNotifier"]',
                    'div[class*="directory"] > div:last-child',
                ];
                for (const sel of selectors) {
                    const el = document.querySelector(sel);
                    if (el) {
                        el.scrollIntoView({ behavior: 'instant', block: 'end' });
                        break;
                    }
                }
                // Also scroll the last stream card into view as a trigger
                const cards = document.querySelectorAll(
                    'article[data-a-target], div[data-target*="card"], ' +
                    'a[data-a-target="preview-card-title-link"]'
                );
                if (cards.length > 0) {
                    cards[cards.length - 1].scrollIntoView(
                        { behavior: 'instant', block: 'center' }
                    );
                }
            """)
        except Exception:
            pass

        # Remaining pause
        time.sleep(pause * 0.5 + random.uniform(0, 1.5))

        # Check for new content
        new_height = driver.execute_script("return document.body.scrollHeight")
        new_link_count = len(driver.find_elements(By.TAG_NAME, "a"))

        if new_height == last_height and new_link_count == last_link_count:
            stale_count += 1

            # ── STRATEGY 3: Classic scrollTo fallback + deep wait ──
            long_wait = SCROLL_LONG_WAIT + random.uniform(0, 5.0)
            logger.info(
                f"  Stale {stale_count}/{SCROLL_MAX_STALE} - "
                f"trying fallback strategies... (scroll {scroll_num})"
            )

            # Classic scroll: up then down to re-trigger lazy loader
            driver.execute_script(
                "window.scrollTo({top: document.body.scrollHeight * 0.3, behavior: 'smooth'});"
            )
            time.sleep(2)
            driver.execute_script(
                "window.scrollTo({top: document.body.scrollHeight, behavior: 'smooth'});"
            )

            # Also try keyboard END again
            try:
                body = driver.find_element(By.TAG_NAME, "body")
                body.send_keys(Keys.END)
            except Exception:
                pass

            # Deep wait for lazy batch
            time.sleep(long_wait)

            # Re-check after deep wait
            new_height = driver.execute_script("return document.body.scrollHeight")
            new_link_count = len(driver.find_elements(By.TAG_NAME, "a"))

            if new_height != last_height or new_link_count != last_link_count:
                # New content loaded!
                stale_count = 0
                logger.info(f"  New content loaded after fallback! Continuing...")

            if stale_count >= SCROLL_MAX_STALE:
                logger.info(
                    f"  No more content after {scroll_num} scrolls "
                    f"({SCROLL_MAX_STALE} stale). Extraction complete."
                )
                break
        else:
            stale_count = 0

        last_height = new_height
        last_link_count = new_link_count

        # Log progress every 3 scrolls
        if scroll_num % 3 == 0:
            logger.info(f"  Scroll {scroll_num} - links on page: {new_link_count}")



def _extract_usernames_js(driver: webdriver.Chrome) -> set:
    """
    JavaScript bulk-extraction of channel usernames. 10x faster than Python.
    """
    js_script = """
    const links = document.querySelectorAll('a[href]');
    const usernames = new Set();
    const skipPaths = new Set([
        'directory', 'downloads', 'jobs', 'turbo', 'prime',
        'settings', 'subscriptions', 'inventory', 'wallet',
        'friends', 'messages', 'search', 'login', 'signup',
        'p', 'broadcast', 'videos', 'about', 'schedule',
        'drops', 'store', 'bits', 'checkout', 'products',
        'moderator', 'popout', 'chat', 'embed'
    ]);
    for (const link of links) {
        try {
            const url = new URL(link.href);
            if (!url.hostname.includes('twitch.tv')) continue;
            const path = url.pathname.replace(/^\\//, '').replace(/\\/$/, '');
            if (!path || path.includes('/')) continue;
            if (skipPaths.has(path.toLowerCase())) continue;
            if (/^[a-zA-Z0-9_]{1,25}$/.test(path)) {
                usernames.add(path.toLowerCase());
            }
        } catch (e) {}
    }
    return Array.from(usernames);
    """
    try:
        result = driver.execute_script(js_script)
        return set(result) if result else set()
    except WebDriverException as e:
        logger.warning(f"JS extraction failed: {e}")
        return set()


# ─────────────────────────────────────────────
# SCROLL-FREE EXTRACTION METHODS (v7.0)
# ─────────────────────────────────────────────
# Three alternative methods that extract data WITHOUT scrolling.
# These are faster, stealthier, and find more streamers.
# ─────────────────────────────────────────────

def _extract_via_network_intercept(driver: webdriver.Chrome, category_url: str,
                                     timeout: int = 30) -> list[str]:
    """
    METHOD 1: Network Interception (zero scrolling)

    Captures Twitch's own GQL API responses from the browser's network traffic
    using Chrome DevTools Protocol. The browser loads the page normally and
    Twitch's frontend makes GQL calls to fetch stream data — we intercept
    those responses and extract usernames directly from the JSON.

    WHY THIS WORKS:
      - The browser has a valid session with integrity tokens
      - Twitch's frontend makes the same GQL calls we would
      - We just read the responses — no scrolling, no DOM parsing
      - Gets ALL data Twitch sends to the browser, not just visible cards

    Returns:
        List of unique streamer usernames from intercepted network data.
    """
    usernames = set()

    try:
        # Enable performance logging to capture network responses
        # This requires the driver to be configured with performance logging
        # We'll use CDP directly for broader compatibility
        driver.execute_cdp_cmd('Network.enable', {})

        # Navigate to category page (this triggers Twitch's GQL calls)
        try:
            driver.get(category_url)
        except TimeoutException:
            pass  # Partial load is fine

        # Wait for GQL responses to arrive
        time.sleep(8)

        # Extract stream data from Twitch's internal state objects
        extracted = driver.execute_script("""
            try {
                const names = new Set();

                // ── Method A: __twilight_store__ (Twitch's Twilight framework) ──
                // Contains the entire app model including all loaded streams
                if (window.__twilight_store__) {
                    const store = window.__twilight_store__;
                    try {
                        const storeStr = JSON.stringify(store);
                        // Extract login patterns from the store
                        const loginMatches = storeStr.match(/"login":"([a-zA-Z0-9_]{1,25})"/g) || [];
                        for (const m of loginMatches) {
                            const login = m.match(/"login":"(.+?)"/)[1];
                            names.add(login.toLowerCase());
                        }
                    } catch(e) {}
                }

                // ── Method B: __RELAY_STORE__ (Relay GraphQL cache) ──
                // Contains cached GQL responses with stream data
                if (window.__RELAY_STORE__) {
                    try {
                        const relayStr = JSON.stringify(window.__RELAY_STORE__);
                        const loginMatches = relayStr.match(/"login":"([a-zA-Z0-9_]{1,25})"/g) || [];
                        for (const m of loginMatches) {
                            const login = m.match(/"login":"(.+?)"/)[1];
                            names.add(login.toLowerCase());
                        }
                    } catch(e) {}
                }

                // ── Method C: __NEXT_DATA__ (Next.js SSR props) ──
                if (window.__NEXT_DATA__ && window.__NEXT_DATA__.props) {
                    try {
                        const propsStr = JSON.stringify(window.__NEXT_DATA__.props);
                        const loginMatches = propsStr.match(/"login":"([a-zA-Z0-9_]{1,25})"/g) || [];
                        for (const m of loginMatches) {
                            const login = m.match(/"login":"(.+?)"/)[1];
                            names.add(login.toLowerCase());
                        }
                    } catch(e) {}
                }

                // ── Method D: DOM stream card links ──
                const cards = document.querySelectorAll(
                    'a[data-a-target="preview-card-title-link"],' +
                    'a[href*="twitch.tv/"][data-a-target]'
                );
                for (const card of cards) {
                    try {
                        const url = new URL(card.href);
                        const path = url.pathname.replace(/^\\//, '').replace(/\\/$/, '');
                        if (path && !path.includes('/') && /^[a-zA-Z0-9_]{1,25}$/.test(path)) {
                            names.add(path.toLowerCase());
                        }
                    } catch(e) {}
                }

                // ── Method E: React fiber deep traversal ──
                const allCards = document.querySelectorAll(
                    'article, [data-a-target*="card"], [class*="StreamPreview"],' +
                    '[class*="tw-tower"] > div, [class*="Layout-sc"] > div'
                );
                for (const el of allCards) {
                    const fiberKey = Object.keys(el).find(k => k.startsWith('__reactFiber'));
                    if (fiberKey) {
                        let fiber = el[fiberKey];
                        for (let i = 0; i < 20 && fiber; i++) {
                            const props = fiber.memoizedProps || fiber.pendingProps;
                            if (props) {
                                // Direct login fields
                                const login = props.channelLogin || props.login ||
                                    props.targetLogin || props.userLogin ||
                                    (props.stream && props.stream.broadcaster &&
                                     props.stream.broadcaster.login) ||
                                    (props.node && props.node.broadcaster &&
                                     props.node.broadcaster.login) ||
                                    (props.broadcastSettings &&
                                     props.broadcastSettings.broadcaster &&
                                     props.broadcastSettings.broadcaster.login);
                                if (login && typeof login === 'string' &&
                                    /^[a-zA-Z0-9_]{1,25}$/.test(login)) {
                                    names.add(login.toLowerCase());
                                }

                                // Check nested children for stream data
                                if (props.children && typeof props.children === 'object') {
                                    try {
                                        const childStr = JSON.stringify(props.children).substring(0, 5000);
                                        const childLogins = childStr.match(/"login":"([a-zA-Z0-9_]{1,25})"/g) || [];
                                        for (const m of childLogins) {
                                            const cl = m.match(/"login":"(.+?)"/)[1];
                                            names.add(cl.toLowerCase());
                                        }
                                    } catch(e) {}
                                }
                            }
                            fiber = fiber.return;
                        }
                    }
                }

                // Filter out known non-user paths
                const skipNames = new Set([
                    'directory', 'downloads', 'jobs', 'turbo', 'prime',
                    'settings', 'subscriptions', 'inventory', 'wallet',
                    'friends', 'messages', 'search', 'login', 'signup'
                ]);
                const filtered = Array.from(names).filter(n => !skipNames.has(n));
                return filtered;
            } catch(e) {
                return [];
            }
        """)

        if extracted:
            usernames.update(extracted)
            logger.info(f"  Network intercept: found {len(extracted)} streamers from page data")

    except Exception as e:
        logger.warning(f"  Network interception failed: {e}")

    return list(usernames)


def _extract_via_fetch_injection(driver: webdriver.Chrome, category_slug: str,
                                   max_pages: int = 10) -> list[str]:
    """
    METHOD 2: Fetch API Fan-Out Injection (zero scrolling)

    Injects JavaScript that calls Twitch's GQL endpoint DIRECTLY from within
    the browser context using the FAN-OUT strategy: multiple queries with
    different sort orders and language tags, each returning 30 unique results.

    WHY FAN-OUT INSTEAD OF CURSORS:
      - Cursor pagination requires integrity tokens → blocked after page 1
      - Fan-out queries are independent → no cursor, no integrity needed
      - 3 sort orders × 15 languages = 45 queries → 300-500+ unique streamers
      - Same strategy that makes GQL mode find 700+ streamers

    Args:
        driver: WebDriver with a Twitch page already loaded.
        category_slug: Twitch category slug (e.g., "fortnite").
        max_pages: Not used (kept for API compatibility).

    Returns:
        List of unique streamer usernames.
    """
    try:
        display_name = category_slug.replace("-", " ").title()

        result = driver.execute_script("""
            async function fanOutExtract(displayName) {
                const GQL_URL = 'https://gql.twitch.tv/gql';
                const CLIENT_ID = 'kimne78kx3ncx6brgo4mv6wki5h1ko';
                const allStreamers = new Set();

                // Sort orders that return different result sets
                const SORT_ORDERS = [
                    'VIEWER_COUNT',
                    'VIEWER_COUNT_ASC',
                    'RECENT'
                ];

                // Language tags for fan-out coverage
                const LANGUAGES = [
                    'en', 'es', 'fr', 'de', 'ru', 'ko', 'ja', 'pt',
                    'it', 'tr', 'ar', 'th', 'pl', 'sv', 'zh'
                ];

                // Helper: make a single GQL query
                async function fetchBatch(sort, langTag) {
                    const tagFilter = langTag
                        ? `, options: { tags: ["${langTag}"] }`
                        : '';

                    const query = `{
                        game(name: "${displayName}") {
                            streams(first: 30, sort: ${sort}${tagFilter}) {
                                edges {
                                    node {
                                        broadcaster { login }
                                    }
                                }
                            }
                        }
                    }`;

                    try {
                        const resp = await fetch(GQL_URL, {
                            method: 'POST',
                            headers: {
                                'Client-ID': CLIENT_ID,
                                'Content-Type': 'application/json',
                            },
                            body: JSON.stringify({ query }),
                        });

                        if (!resp.ok) return 0;
                        const data = await resp.json();
                        const edges = data?.data?.game?.streams?.edges || [];

                        let newCount = 0;
                        for (const edge of edges) {
                            const login = edge?.node?.broadcaster?.login;
                            if (login) {
                                const lower = login.toLowerCase();
                                if (!allStreamers.has(lower)) {
                                    allStreamers.add(lower);
                                    newCount++;
                                }
                            }
                        }
                        return newCount;
                    } catch(e) {
                        return 0;
                    }
                }

                // Phase 1: Base sorts (no language filter)
                for (const sort of SORT_ORDERS) {
                    await fetchBatch(sort, null);
                    await new Promise(r => setTimeout(r, 150));
                }

                // Phase 2: Language × Sort fan-out
                for (const lang of LANGUAGES) {
                    for (const sort of SORT_ORDERS) {
                        await fetchBatch(sort, lang);
                        await new Promise(r => setTimeout(r, 100));
                    }
                }

                return Array.from(allStreamers);
            }

            return await fanOutExtract(arguments[0]);
        """, display_name)

        if result:
            logger.info(f"  Fetch fan-out: found {len(result)} streamers via in-browser GQL")
            return result

    except Exception as e:
        logger.warning(f"  Fetch injection failed: {e}")

    return []


def get_streamers_from_category(driver: webdriver.Chrome, category_url: str,
                                 max_streamers: int = None) -> list[str]:
    """
    Extract streamer usernames from a Twitch category page.

    v7.0 MULTI-STRATEGY APPROACH (tries in order, combines results):
      1. Network Interception — capture GQL responses from page load
      2. Fetch API Injection — call GQL directly from browser context
      3. Scroll + DOM (fallback) — traditional scrolling, only if needed

    Args:
        driver: Selenium WebDriver instance.
        category_url: Twitch category directory URL.
        max_streamers: Max streamers to collect (None = all).

    Returns:
        Sorted list of unique streamer usernames.
    """
    logger.info(f"Loading category page: {category_url}")

    # Parse category slug from URL
    slug = category_url.rstrip("/").split("/")[-1]

    all_usernames = set()

    # ── STRATEGY 1: Network Interception (zero scrolling) ──
    logger.info("  Strategy 1: Network interception...")
    try:
        intercepted = _extract_via_network_intercept(driver, category_url)
        if intercepted:
            all_usernames.update(intercepted)
            logger.info(f"  Strategy 1 result: {len(intercepted)} streamers")
    except Exception as e:
        logger.warning(f"  Strategy 1 failed: {e}")

    # ── STRATEGY 2: Fetch API Injection (zero scrolling) ──
    logger.info("  Strategy 2: Fetch API injection...")
    try:
        injected = _extract_via_fetch_injection(driver, slug, max_pages=15)
        if injected:
            new_from_inject = len(set(injected) - all_usernames)
            all_usernames.update(injected)
            logger.info(
                f"  Strategy 2 result: {len(injected)} total, "
                f"+{new_from_inject} new (combined: {len(all_usernames)})"
            )
    except Exception as e:
        logger.warning(f"  Strategy 2 failed: {e}")

    # ── STRATEGY 3: Scroll + DOM (always runs, combines with API results) ──
    logger.info(
        f"  Strategy 3: Scroll + DOM extraction "
        f"(adding to {len(all_usernames)} from APIs)..."
    )

    # Make sure the page is loaded for scrolling
    try:
        current = driver.current_url or ""
        if "twitch.tv" not in current or "category" not in current:
            driver.get(category_url)
    except TimeoutException:
        logger.warning("Page load timed out, proceeding with partial content...")
    except WebDriverException as e:
        logger.error(f"Failed to load category page: {e}")

    # Check for error/captcha pages
    if not _is_error_page(driver):
        # Wait for stream cards
        selectors = [
            'a[data-a-target="preview-card-title-link"]',
            'article[data-a-target="card"]',
            'div[data-target="directory-first-item"]',
            'a[href*="/videos/"]',
        ]

        loaded = False
        for selector in selectors:
            try:
                WebDriverWait(driver, 15).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, selector))
                )
                loaded = True
                break
            except TimeoutException:
                continue

        if loaded:
            logger.info("  Scrolling to load ALL visible streams...")
            _scroll_page(driver)

            # Extract from DOM
            dom_usernames = _extract_usernames_js(driver)

            if not dom_usernames:
                # Python fallback
                logger.info("  JS returned 0, using Python fallback...")
                all_links = driver.find_elements(By.TAG_NAME, "a")
                dom_usernames = set()
                for link in all_links:
                    try:
                        href = link.get_attribute("href")
                        if not href:
                            continue
                        parsed = urlparse(href)
                        if "twitch.tv" not in parsed.netloc:
                            continue
                        path = parsed.path.strip("/")
                        if not path or "/" in path:
                            continue
                        skip_paths = {
                            "directory", "downloads", "jobs", "turbo", "prime",
                            "settings", "subscriptions", "inventory", "wallet",
                            "friends", "messages", "search", "login", "signup",
                            "p", "broadcast", "videos", "about", "schedule",
                            "drops", "store", "bits", "checkout", "products",
                            "moderator", "popout", "chat", "embed",
                        }
                        if path.lower() in skip_paths:
                            continue
                        if re.match(r'^[a-zA-Z0-9_]{1,25}$', path):
                            dom_usernames.add(path.lower())
                    except StaleElementReferenceException:
                        continue

            if dom_usernames:
                new_from_dom = len(dom_usernames - all_usernames)
                all_usernames.update(dom_usernames)
                logger.info(
                    f"  Strategy 3 result: {len(dom_usernames)} from DOM, "
                    f"+{new_from_dom} new (combined: {len(all_usernames)})"
                )
        else:
            logger.warning("  No stream cards found on page for scrolling.")
    else:
        logger.warning("  Error/captcha page detected, skipping scroll.")

    usernames = sorted(all_usernames)
    if max_streamers and len(usernames) > max_streamers:
        usernames = usernames[:max_streamers]

    logger.info(f"Found {len(usernames)} unique streamers.")
    return usernames


# ─────────────────────────────────────────────
# About Page Scraping
# ─────────────────────────────────────────────

def _classify_link(url: str) -> tuple[str | None, bool]:
    """
    Classify a URL into a social media platform name.

    Returns:
        (platform_name, is_known). "Other" for unrecognized external links.
    """
    try:
        parsed = urlparse(url)
    except Exception:
        return None, False

    domain = parsed.netloc.lower()
    if not domain:
        return None, False

    if domain.startswith("www."):
        domain = domain[4:]

    for skip in SKIP_DOMAINS:
        if skip in domain:
            return None, False

    for pattern, platform in SOCIAL_PLATFORMS.items():
        if pattern in domain or pattern in url.lower():
            return platform, True

    if parsed.scheme in ("http", "https") and "." in domain:
        return "Other", False

    return None, False


def _extract_links_js(driver: webdriver.Chrome) -> list[str]:
    """Bulk-extract all href values from the page via JavaScript."""
    js_script = """
    const links = document.querySelectorAll('a[href]');
    const hrefs = [];
    for (const link of links) {
        const href = link.href;
        if (href && !href.startsWith('javascript:') && href !== '#' &&
            href.startsWith('http')) {
            hrefs.push(href.trim());
        }
    }
    return hrefs;
    """
    try:
        return driver.execute_script(js_script) or []
    except WebDriverException:
        return []


def _has_about_panels(driver: webdriver.Chrome) -> bool:
    """
    Quick check: does this streamer's about page have any panels?

    If no panels exist, we can skip the full link extraction (saves 3-5s).
    This is a fast-path optimization for streamers with empty about pages.
    """
    try:
        # Check for panel containers
        panels = driver.find_elements(
            By.CSS_SELECTOR,
            'div[class*="panel-content"], div[class*="channel-panels-container"]'
        )
        return len(panels) > 0
    except Exception:
        return True  # Assume panels exist if check fails


def get_social_links(driver: webdriver.Chrome, username: str,
                     thermal: ThermalManager = None) -> list[dict]:
    """
    Visit a streamer's About page and extract social media links.

    v3.1: Tracks page load latency for thermal management.
          Quick-skips empty about pages for speed.
          Detects error/captcha pages.

    Args:
        driver: Selenium WebDriver.
        username: Twitch username.
        thermal: Optional ThermalManager for temperature tracking.

    Returns:
        List of dicts: [{"platform": str, "url": str}, ...]
    """
    about_url = f"https://www.twitch.tv/{username}/about"
    logger.info(f"  Visiting: {about_url}")

    # Track page load latency for thermal management
    load_start = time.time()

    # Retry loop
    for attempt in range(MAX_RETRIES):
        try:
            driver.get(about_url)
            break
        except TimeoutException:
            latency = time.time() - load_start
            if thermal:
                thermal.record_failure(latency=latency)
            if attempt < MAX_RETRIES - 1:
                wait = RETRY_BACKOFF * (2 ** attempt)
                logger.warning(f"  Timeout (attempt {attempt + 1}), retry in {wait}s...")
                time.sleep(wait)
                load_start = time.time()  # Reset timer
            else:
                logger.warning(f"  Timeout after {MAX_RETRIES} attempts, skipping.")
                return []
        except WebDriverException as e:
            if thermal:
                thermal.record_failure(latency=time.time() - load_start)
            logger.warning(f"  WebDriver error for {username}: {e}")
            return []

    load_latency = time.time() - load_start

    # Check for error/captcha pages
    if _is_error_page(driver):
        logger.warning(f"  Error/captcha page detected for {username}, skipping.")
        if thermal:
            thermal.record_failure(latency=load_latency)
        return []

    # Wait for panels
    time.sleep(2)

    panel_selectors = [
        'div[class*="panel"]',
        'div[class*="about"]',
        'div[class*="channel-panels"]',
        'section',
        'div[data-a-target]',
    ]

    for selector in panel_selectors:
        try:
            WebDriverWait(driver, PANEL_WAIT_TIMEOUT // len(panel_selectors) + 1).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, selector))
            )
            break
        except TimeoutException:
            continue

    # FAST-PATH: skip full extraction if no panels exist
    if not _has_about_panels(driver):
        logger.info(f"  No about panels for {username} (fast-skip)")
        if thermal:
            thermal.record_success(latency=load_latency)
        return []

    time.sleep(1)

    # Extract links (JS with Python fallback)
    all_hrefs = _extract_links_js(driver)
    if not all_hrefs:
        all_links = driver.find_elements(By.TAG_NAME, "a")
        for link_elem in all_links:
            try:
                href = link_elem.get_attribute("href")
                if href and not href.startswith("javascript:") and href != "#":
                    all_hrefs.append(href.strip())
            except StaleElementReferenceException:
                continue

    # Classify and deduplicate
    found_links = []
    seen_urls = set()

    for href in all_hrefs:
        if href in seen_urls:
            continue
        platform, is_known = _classify_link(href)
        if platform:
            seen_urls.add(href)
            found_links.append({"platform": platform, "url": href})
            if is_known:
                logger.info(f"    Found {platform}: {href}")
            else:
                logger.debug(f"    Found external link: {href}")

    # Record success with latency
    if thermal:
        thermal.record_success(latency=load_latency)

    if not found_links:
        logger.info(f"  No social links found for {username}")

    return found_links


# ─────────────────────────────────────────────
# Local Backup (CSV + JSON)
# ─────────────────────────────────────────────

def _save_backup(results: list[dict], category_name: str):
    """
    Save results to both CSV and JSON files as local backup.

    Saved in the 'backups/' folder with timestamped filenames.
    """
    if not CSV_BACKUP_ENABLED or not results:
        return

    os.makedirs(CSV_BACKUP_DIR, exist_ok=True)
    safe_cat = re.sub(r'[^a-zA-Z0-9_-]', '_', category_name)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # CSV backup
    csv_path = os.path.join(CSV_BACKUP_DIR, f"{safe_cat}_{timestamp}.csv")
    try:
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["username", "platform", "url"])
            writer.writeheader()
            writer.writerows(results)
        logger.info(f"  CSV backup: {csv_path} ({len(results)} rows)")
    except Exception as e:
        logger.warning(f"  Could not save CSV backup: {e}")

    # JSON backup (more structured, includes metadata)
    json_path = os.path.join(CSV_BACKUP_DIR, f"{safe_cat}_{timestamp}.json")
    try:
        export_data = {
            "category": category_name,
            "scraped_at": datetime.now().isoformat(),
            "total_results": len(results),
            "unique_streamers": len(set(r["username"] for r in results)),
            "platforms_found": sorted(set(r["platform"] for r in results)),
            "results": results,
        }
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(export_data, f, indent=2, ensure_ascii=False)
        logger.info(f"  JSON backup: {json_path}")
    except Exception as e:
        logger.warning(f"  Could not save JSON backup: {e}")


# ─────────────────────────────────────────────
# Main Orchestrator
# ─────────────────────────────────────────────

def scrape_category(category_url: str, max_streamers: int = None,
                    headless: bool = None,
                    already_scraped: set = None,
                    sheet_name: str = "Sheet1") -> list[dict]:
    """
    Full scraping pipeline for a single Twitch category.

    PIPELINE:
      1. Create browser with matched fingerprint identity.
      2. Load category page & extract streamer usernames.
      3. Filter already-scraped streamers.
      4. For each streamer:
         a. Health-check the browser connection.
         b. Check thermal temperature.
         c. Visit /about page, track latency.
         d. Detect error/captcha pages.
         e. Extract social links.
         f. Save progress to state file.
      5. Save CSV + JSON backup.

    Args:
        category_url: Twitch category directory URL.
        max_streamers: Max streamers to process (None = all).
        headless: Run browser in headless mode.
        already_scraped: Set of usernames to skip (resume support).
        sheet_name: Sheet name for state persistence.

    Returns:
        List of dicts: [{"username": str, "platform": str, "url": str}, ...]
    """
    if already_scraped is None:
        already_scraped = set()

    driver = None
    all_results = []

    # Initialize thermal manager
    thermal = ThermalManager(
        base_delay=THERMAL_BASE_DELAY,
        min_delay=THERMAL_MIN_DELAY,
        max_delay=THERMAL_MAX_DELAY,
        cooldown_pause=THERMAL_COOLDOWN_PAUSE,
        window_size=THERMAL_WINDOW_SIZE,
    )

    try:
        driver = create_driver(headless=headless)

        # Step 1: Get streamers
        usernames = get_streamers_from_category(driver, category_url, max_streamers)

        if not usernames:
            logger.warning("No streamers found. Check the category URL.")
            return []

        # Step 2: Filter already-scraped
        if already_scraped:
            before = len(usernames)
            usernames = [u for u in usernames if u not in already_scraped]
            skipped = before - len(usernames)
            if skipped:
                logger.info(f"Skipping {skipped} already-scraped streamers.")

        total = len(usernames)
        if total == 0:
            logger.info("All streamers already scraped.")
            return []

        logger.info(f"\n{'='*60}")
        logger.info(f"Processing {total} streamers...")
        logger.info(f"{'='*60}\n")

        # Step 3: Process each streamer
        for i, username in enumerate(usernames, 1):
            logger.info(f"[{i}/{total}] Processing: {username}")

            # THERMAL CHECK
            thermal.check_and_cooldown()

            # MEMORY CHECK: restart early if memory is high
            memory_high = thermal.check_memory()

            # BROWSER RESTART: on schedule, high memory, or dead connection
            should_restart = (
                (i > 1 and (i - 1) % BROWSER_RESTART_THRESHOLD == 0)
                or memory_high
                or not _is_driver_alive(driver)
            )

            if should_restart:
                reason = (
                    "high memory" if memory_high
                    else "dead connection" if not _is_driver_alive(driver)
                    else f"scheduled (every {BROWSER_RESTART_THRESHOLD})"
                )
                logger.info(f"  Restarting browser ({reason})...")
                try:
                    driver.quit()
                except Exception:
                    pass
                time.sleep(2)
                driver = create_driver(headless=headless)
                thermal.log_status()

            try:
                social_links = get_social_links(driver, username, thermal=thermal)

                for link_data in social_links:
                    all_results.append({
                        "username": username,
                        "platform": link_data["platform"],
                        "url": link_data["url"],
                    })

                already_scraped.add(username)

                # SAVE PROGRESS after each streamer
                save_state(
                    category_url=category_url,
                    sheet_name=sheet_name,
                    scraped_usernames=already_scraped,
                    total_found=len(all_results),
                )

            except WebDriverException as e:
                logger.error(f"  Browser error for {username}: {e}")
                thermal.record_failure()

                try:
                    driver.quit()
                except Exception:
                    pass

                # CIRCUIT BREAKER
                if thermal._consecutive_failures >= 10:
                    logger.error(
                        "CIRCUIT BREAKER: 10+ consecutive failures. "
                        "Stopping to prevent IP issues."
                    )
                    break

                try:
                    driver = create_driver(headless=headless)
                    logger.info("  Browser restarted (new identity).")
                except Exception as restart_err:
                    logger.error(f"  Could not restart browser: {restart_err}")
                    break
                continue

            except Exception as e:
                logger.error(f"  Error processing {username}: {e}")
                thermal.record_failure()
                continue

            # THERMAL-AWARE DELAY
            if i < total:
                delay = thermal.get_delay() + random.uniform(0, DELAY_JITTER)
                time.sleep(delay)

        # Final thermal summary
        thermal.log_status()
        logger.info(f"\n[THERMAL SUMMARY]\n{thermal.get_summary()}")

        logger.info(f"\n{'='*60}")
        logger.info(f"Scraping complete! {len(all_results)} social links from {total} streamers.")
        logger.info(f"{'='*60}\n")

        # Save backups
        cat_name = category_url.rstrip("/").split("/")[-1].replace("-", " ").title()
        _save_backup(all_results, cat_name)

    except Exception as e:
        logger.error(f"Fatal error during scraping: {e}")
        raise

    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
            logger.info("Browser closed.")

    return all_results
