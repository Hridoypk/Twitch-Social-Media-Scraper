"""
state.py - Progress Persistence & Crash Recovery

This module saves scraping progress to a local JSON file so that
if the script crashes, gets interrupted, or your PC restarts,
you can resume exactly where you left off.

HOW IT WORKS:
  1. After processing each streamer, the state is saved to disk.
  2. On startup with --resume, the state file is loaded.
  3. Already-scraped usernames are skipped automatically.
  4. Results collected so far are preserved and merged.

STATE FILE LOCATION:
  d:\\aamir project\\twitch\\state\\<category_name>_state.json

WHAT THE USER NEEDS TO KNOW:
  - State files are created automatically in the 'state/' folder.
  - Use --resume to pick up where you left off.
  - Use --clear-state to delete state files and start fresh.
  - State files are small (just usernames + metadata, not full results).
"""

import json
import os
import re
import logging
from datetime import datetime

from config import BASE_DIR

logger = logging.getLogger(__name__)

STATE_DIR = os.path.join(BASE_DIR, "state")


def _get_state_path(category_url: str, sheet_name: str) -> str:
    """
    Generate a state file path from the category URL and sheet name.

    Converts the URL to a safe filename.
    Example: "just-chatting" + "Sheet1" -> "just_chatting_Sheet1_state.json"
    """
    os.makedirs(STATE_DIR, exist_ok=True)

    # Extract category name from URL
    cat_name = category_url.rstrip("/").split("/")[-1]
    # Make filesystem-safe
    safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', cat_name)
    safe_sheet = re.sub(r'[^a-zA-Z0-9_-]', '_', sheet_name)

    return os.path.join(STATE_DIR, f"{safe_name}_{safe_sheet}_state.json")


def save_state(category_url: str, sheet_name: str,
               scraped_usernames: set, total_found: int = 0):
    """
    Save current scraping progress to a JSON file.

    Call this after processing each streamer so progress is never lost.

    Args:
        category_url: The category URL being scraped.
        sheet_name: The target sheet name.
        scraped_usernames: Set of usernames already processed.
        total_found: Total links found so far.
    """
    state_path = _get_state_path(category_url, sheet_name)

    state = {
        "category_url": category_url,
        "sheet_name": sheet_name,
        "scraped_usernames": sorted(scraped_usernames),
        "total_found": total_found,
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(scraped_usernames),
    }

    try:
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        logger.debug(f"State saved: {len(scraped_usernames)} usernames to {state_path}")
    except Exception as e:
        logger.warning(f"Could not save state: {e}")


def load_state(category_url: str, sheet_name: str) -> dict | None:
    """
    Load previously saved scraping progress from a JSON file.

    Args:
        category_url: The category URL being scraped.
        sheet_name: The target sheet name.

    Returns:
        State dict with 'scraped_usernames' (set), 'total_found', etc.
        Returns None if no state file exists.
    """
    state_path = _get_state_path(category_url, sheet_name)

    if not os.path.exists(state_path):
        return None

    try:
        with open(state_path, "r", encoding="utf-8") as f:
            state = json.load(f)

        # Convert list back to set
        state["scraped_usernames"] = set(state.get("scraped_usernames", []))

        logger.info(
            f"Loaded state: {state['count']} usernames from {state.get('last_updated', 'unknown')}"
        )
        return state
    except Exception as e:
        logger.warning(f"Could not load state file: {e}")
        return None


def clear_state(category_url: str = None, sheet_name: str = None):
    """
    Delete state files.

    If category_url and sheet_name are given, deletes that specific state file.
    If neither is given, deletes ALL state files.

    Args:
        category_url: Optional specific category to clear.
        sheet_name: Optional specific sheet to clear.
    """
    if category_url and sheet_name:
        state_path = _get_state_path(category_url, sheet_name)
        if os.path.exists(state_path):
            os.remove(state_path)
            logger.info(f"Cleared state file: {state_path}")
        else:
            logger.info("No state file found to clear.")
    else:
        # Clear all state files
        if os.path.exists(STATE_DIR):
            count = 0
            for f in os.listdir(STATE_DIR):
                if f.endswith("_state.json"):
                    os.remove(os.path.join(STATE_DIR, f))
                    count += 1
            logger.info(f"Cleared {count} state file(s).")
        else:
            logger.info("No state directory found.")


def list_states() -> list[dict]:
    """
    List all saved state files with their metadata.

    Returns:
        List of dicts with state info (category, count, last_updated).
    """
    states = []

    if not os.path.exists(STATE_DIR):
        return states

    for filename in os.listdir(STATE_DIR):
        if not filename.endswith("_state.json"):
            continue

        filepath = os.path.join(STATE_DIR, filename)
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                state = json.load(f)
            states.append({
                "file": filename,
                "category": state.get("category_url", "?"),
                "count": state.get("count", 0),
                "total_found": state.get("total_found", 0),
                "last_updated": state.get("last_updated", "?"),
            })
        except Exception:
            continue

    return states
