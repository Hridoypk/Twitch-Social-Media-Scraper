"""
useragents.py - Automatic User-Agent & Browser Fingerprint Rotation

This module provides MATCHED browser identities - each user-agent comes with
a consistent viewport size, platform, and vendor string. This prevents
detection from fingerprint mismatches (e.g. Mac user-agent with Windows platform).

v3.1 IMPROVEMENTS OVER v3.0:
  - Each UA now includes matching viewport, platform, and vendor metadata.
  - get_rotating_identity() returns a full BrowserIdentity (not just a string).
  - Viewport sizes vary naturally (like real users have different monitors).
  - Platform strings match the OS in the user-agent.

HOW IT WORKS:
  - Contains 25+ real browser identities with matched metadata.
  - get_rotating_identity() returns a full identity (UA + viewport + platform).
  - get_rotating_useragent() still works for backward compatibility.
  - The scraper uses these to configure both Chrome args AND stealth JS.

WHY MATCHED IDENTITIES MATTER:
  - Sites can detect bots by comparing User-Agent OS with navigator.platform.
  - A Mac user-agent with "Win32" platform is an instant red flag.
  - This module ensures all fingerprint signals are internally consistent.
"""

import random
import logging
import threading
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class BrowserIdentity:
    """
    A complete, consistent browser identity.

    All fields are chosen to match each other - e.g. a Mac user-agent
    will have a Mac platform string and a typical Mac screen size.

    Attributes:
        useragent:  The User-Agent header string.
        viewport:   Screen size as (width, height) tuple.
        platform:   navigator.platform value (must match UA OS).
        vendor:     navigator.vendor value.
        os_name:    Friendly OS name for logging.
    """
    useragent: str
    viewport: tuple     # (width, height)
    platform: str       # navigator.platform - MUST match the UA
    vendor: str         # navigator.vendor
    os_name: str        # For logging only


# ─────────────────────────────────────────────
# Pool of MATCHED browser identities.
# Every UA has a consistent viewport + platform + vendor.
#
# TO ADD A NEW IDENTITY:
#   Copy any entry below and change the values. Make sure the
#   platform matches the OS in the user-agent string.
# ─────────────────────────────────────────────
IDENTITIES = [
    # ── Chrome on Windows (most common config) ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        viewport=(1920, 1080), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        viewport=(1536, 864), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        viewport=(1366, 768), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        viewport=(2560, 1440), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        viewport=(1920, 1200), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        viewport=(1680, 1050), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),

    # ── Chrome on Mac ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        viewport=(1440, 900), platform="MacIntel", vendor="Google Inc.", os_name="macOS"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        viewport=(2560, 1600), platform="MacIntel", vendor="Google Inc.", os_name="macOS"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        viewport=(1680, 1050), platform="MacIntel", vendor="Google Inc.", os_name="macOS"
    ),

    # ── Chrome on Linux ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        viewport=(1920, 1080), platform="Linux x86_64", vendor="Google Inc.", os_name="Linux"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        viewport=(1366, 768), platform="Linux x86_64", vendor="Google Inc.", os_name="Linux"
    ),

    # ── Edge on Windows ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0",
        viewport=(1920, 1080), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0",
        viewport=(1536, 864), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36 Edg/123.0.0.0",
        viewport=(2560, 1440), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),

    # ── Firefox on Windows ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
        viewport=(1920, 1080), platform="Win32", vendor="", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
        viewport=(1366, 768), platform="Win32", vendor="", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
        viewport=(1536, 864), platform="Win32", vendor="", os_name="Windows"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
        viewport=(1680, 1050), platform="Win32", vendor="", os_name="Windows"
    ),

    # ── Firefox on Mac ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:126.0) Gecko/20100101 Firefox/126.0",
        viewport=(1440, 900), platform="MacIntel", vendor="", os_name="macOS"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:125.0) Gecko/20100101 Firefox/125.0",
        viewport=(2560, 1600), platform="MacIntel", vendor="", os_name="macOS"
    ),

    # ── Firefox on Linux ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (X11; Linux x86_64; rv:126.0) Gecko/20100101 Firefox/126.0",
        viewport=(1920, 1080), platform="Linux x86_64", vendor="", os_name="Linux"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0",
        viewport=(1366, 768), platform="Linux x86_64", vendor="", os_name="Linux"
    ),

    # ── Safari on Mac ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
        viewport=(1440, 900), platform="MacIntel", vendor="Apple Computer, Inc.", os_name="macOS"
    ),
    BrowserIdentity(
        useragent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
        viewport=(2560, 1600), platform="MacIntel", vendor="Apple Computer, Inc.", os_name="macOS"
    ),

    # ── Opera on Windows ──
    BrowserIdentity(
        useragent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 OPR/110.0.0.0",
        viewport=(1920, 1080), platform="Win32", vendor="Google Inc.", os_name="Windows"
    ),
]


# ─────────────────────────────────────────────
# Rotation state (sequential, no repeats)
# ─────────────────────────────────────────────
_rotation_index = 0
_shuffled_pool = IDENTITIES.copy()
random.shuffle(_shuffled_pool)
_identity_lock = threading.Lock()  # Thread-safe for parallel mode


def get_rotating_identity() -> BrowserIdentity:
    """
    Get the next FULL browser identity in a shuffled rotation.

    Returns a BrowserIdentity with matched UA + viewport + platform.
    Cycles through ALL identities before repeating. Reshuffles on exhaust.

    This is the RECOMMENDED method. Use this instead of get_rotating_useragent().

    Returns:
        BrowserIdentity with all matched fields.
    """
    global _rotation_index, _shuffled_pool

    with _identity_lock:
        if _rotation_index >= len(_shuffled_pool):
            random.shuffle(_shuffled_pool)
            _rotation_index = 0
            logger.debug("Identity pool exhausted, reshuffled for next cycle.")

        identity = _shuffled_pool[_rotation_index]
        _rotation_index += 1

    logger.debug(
        f"Identity [{_rotation_index}/{len(_shuffled_pool)}]: "
        f"{identity.os_name} {identity.viewport[0]}x{identity.viewport[1]} - "
        f"{identity.useragent[:45]}..."
    )
    return identity


def get_rotating_useragent() -> str:
    """
    Backward-compatible: get just the UA string.

    For full fingerprint consistency, use get_rotating_identity() instead.
    """
    return get_rotating_identity().useragent


def get_pool_size() -> int:
    """Return the total number of unique browser identities in the pool."""
    return len(IDENTITIES)
