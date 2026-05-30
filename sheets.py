"""
sheets.py - Google Sheets integration via gspread (optimized).

Authenticates with a service account and writes scraped
Twitch social media data to a Google Spreadsheet.

Key improvements over v1:
  - Singleton client caching (authenticate once, reuse)
  - Batched writes with configurable chunk size
  - Retry logic with exponential backoff on API errors
  - Auto-expanding worksheets (no fixed row limit)
  - Deduplication against existing sheet data
"""

import logging
import time
import threading
from datetime import datetime

import gspread
from google.oauth2.service_account import Credentials

from config import (
    CREDENTIALS_FILE,
    SPREADSHEET_ID,
    GSHEETS_BATCH_SIZE,
    GSHEETS_RETRY_COUNT,
    GSHEETS_RETRY_DELAY,
)

logger = logging.getLogger(__name__)

# Required scopes for reading and writing Google Sheets
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Module-level client cache to avoid re-authenticating every call
_cached_client: gspread.Client | None = None
_sheets_lock = threading.Lock()  # Thread-safe for parallel mode


def authenticate(force_refresh: bool = False) -> gspread.Client:
    """
    Authenticate with Google using service account credentials.

    Uses module-level caching so we only authenticate once per session.
    Set force_refresh=True to force re-authentication (e.g. after token expiry).

    Returns:
        An authorized gspread Client instance.
    """
    global _cached_client

    if _cached_client is not None and not force_refresh:
        return _cached_client

    logger.info("Authenticating with Google Sheets API...")
    creds = Credentials.from_service_account_file(CREDENTIALS_FILE, scopes=SCOPES)
    client = gspread.authorize(creds)
    _cached_client = client
    logger.info("Authentication successful.")
    return client


def _retry_api_call(func, *args, max_retries=None, base_delay=None, **kwargs):
    """
    Execute a Google Sheets API call with retry logic.

    Handles rate limiting (429), server errors (500/503), and
    transient connection issues with exponential backoff.

    Args:
        func: The API function to call.
        max_retries: Maximum number of retries.
        base_delay: Base delay in seconds between retries.
        *args, **kwargs: Arguments passed to the function.

    Returns:
        The result of the function call.
    """
    if max_retries is None:
        max_retries = GSHEETS_RETRY_COUNT
    if base_delay is None:
        base_delay = GSHEETS_RETRY_DELAY

    last_exception = None

    for attempt in range(max_retries + 1):
        try:
            return func(*args, **kwargs)
        except gspread.exceptions.APIError as e:
            last_exception = e
            status_code = e.response.status_code if hasattr(e, 'response') else None

            if status_code in (429, 500, 503) and attempt < max_retries:
                wait = base_delay * (2 ** attempt)
                logger.warning(
                    f"Sheets API error {status_code} (attempt {attempt + 1}/{max_retries + 1}), "
                    f"retrying in {wait}s..."
                )
                time.sleep(wait)
            else:
                raise
        except Exception as e:
            last_exception = e
            if attempt < max_retries:
                wait = base_delay * (2 ** attempt)
                logger.warning(
                    f"Sheets API error (attempt {attempt + 1}/{max_retries + 1}): {e}, "
                    f"retrying in {wait}s..."
                )
                time.sleep(wait)
            else:
                raise

    raise last_exception


def get_spreadsheet(client: gspread.Client, spreadsheet_id: str = None) -> gspread.Spreadsheet:
    """
    Open a Google Spreadsheet by its ID, with retry logic.

    Args:
        client: Authorized gspread client.
        spreadsheet_id: The spreadsheet ID. Defaults to config value.

    Returns:
        gspread Spreadsheet object.
    """
    if spreadsheet_id is None:
        spreadsheet_id = SPREADSHEET_ID

    spreadsheet = _retry_api_call(client.open_by_key, spreadsheet_id)
    logger.info(f"Opened spreadsheet: {spreadsheet.title}")
    return spreadsheet


def get_or_create_worksheet(spreadsheet: gspread.Spreadsheet,
                             sheet_name: str) -> gspread.Worksheet:
    """
    Get an existing worksheet by name, or create it if it doesn't exist.
    New worksheets start with 5000 rows to avoid early resizing.

    Args:
        spreadsheet: The gspread Spreadsheet object.
        sheet_name: Name of the worksheet.

    Returns:
        gspread Worksheet object.
    """
    try:
        worksheet = spreadsheet.worksheet(sheet_name)
        logger.info(f"Using existing worksheet: '{sheet_name}'")
    except gspread.exceptions.WorksheetNotFound:
        worksheet = _retry_api_call(
            spreadsheet.add_worksheet,
            title=sheet_name, rows=5000, cols=10
        )
        logger.info(f"Created new worksheet: '{sheet_name}'")

        # Add headers
        headers = ["Username", "Platform", "URL", "Scraped At", "Category"]
        _retry_api_call(worksheet.update, "A1:E1", [headers])

        # Format header row (bold, colored background)
        _retry_api_call(worksheet.format, "A1:E1", {
            "textFormat": {"bold": True},
            "backgroundColor": {"red": 0.56, "green": 0.27, "blue": 1.0},
            "horizontalAlignment": "CENTER",
        })

    return worksheet


def _ensure_worksheet_capacity(worksheet: gspread.Worksheet, needed_rows: int):
    """
    Expand the worksheet if it doesn't have enough rows.
    Adds rows in chunks of 1000 to minimize API calls.

    Args:
        worksheet: The gspread Worksheet object.
        needed_rows: Total number of rows needed.
    """
    current_rows = worksheet.row_count
    if needed_rows > current_rows:
        extra = max(1000, needed_rows - current_rows + 500)  # Add buffer
        _retry_api_call(worksheet.add_rows, extra)
        logger.info(f"Expanded worksheet by {extra} rows (now {current_rows + extra}).")


def get_existing_data(spreadsheet_id: str, sheet_name: str) -> set:
    """
    Read existing data from the sheet and return a set of
    (username, platform, url) tuples for deduplication.

    Args:
        spreadsheet_id: Google Spreadsheet ID.
        sheet_name: Name of the worksheet.

    Returns:
        Set of (username, platform, url) tuples.
    """
    try:
        client = authenticate()
        spreadsheet = get_spreadsheet(client, spreadsheet_id)
        worksheet = spreadsheet.worksheet(sheet_name)
        all_values = _retry_api_call(worksheet.get_all_values)

        existing = set()
        for row in all_values[1:]:  # Skip header
            if len(row) >= 3:
                existing.add((row[0].lower(), row[1], row[2]))
        return existing

    except gspread.exceptions.WorksheetNotFound:
        return set()
    except Exception as e:
        logger.warning(f"Could not read existing data for dedup: {e}")
        return set()


def write_results(spreadsheet_id: str, sheet_name: str,
                  data: list[dict], category: str = "",
                  deduplicate: bool = True) -> int:
    """
    Write scraped results to a Google Sheet.

    Each dict in data should have: username, platform, url.
    Appends rows below any existing data. Handles:
      - Deduplication against existing sheet data
      - Batched writes to avoid API limits
      - Auto-expanding worksheets
      - Retry logic on transient API errors

    Args:
        spreadsheet_id: Google Spreadsheet ID.
        sheet_name: Name of the worksheet to write to.
        data: List of result dicts from the scraper.
        category: Category name/URL for reference.
        deduplicate: If True, skip rows already in the sheet.

    Returns:
        Number of rows written (after dedup).
    """
    if not data:
        logger.warning("No data to write.")
        return 0

    with _sheets_lock:
        client = authenticate()
        spreadsheet = get_spreadsheet(client, spreadsheet_id)
        worksheet = get_or_create_worksheet(spreadsheet, sheet_name)

    # Deduplication: check what's already in the sheet
    if deduplicate:
        existing = set()
        try:
            all_values = _retry_api_call(worksheet.get_all_values)
            for row in all_values[1:]:
                if len(row) >= 3:
                    existing.add((row[0].lower(), row[1], row[2]))
        except Exception as e:
            logger.warning(f"Dedup check failed, writing all rows: {e}")
            existing = set()

        original_count = len(data)
        data = [
            item for item in data
            if (item.get("username", "").lower(), item.get("platform", ""), item.get("url", ""))
            not in existing
        ]
        dupes = original_count - len(data)
        if dupes:
            logger.info(f"Skipped {dupes} duplicate rows.")

    if not data:
        logger.info("All rows already exist in the sheet. Nothing to write.")
        return 0

    # Find the next empty row
    try:
        existing_values = _retry_api_call(worksheet.get_all_values)
        next_row = len(existing_values) + 1
    except Exception:
        next_row = 2  # Assume header exists

    # If sheet is empty (no headers), add them first
    if next_row == 1:
        headers = ["Username", "Platform", "URL", "Scraped At", "Category"]
        _retry_api_call(worksheet.update, "A1:E1", [headers])
        next_row = 2

    # Prepare rows
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    for item in data:
        rows.append([
            item.get("username", ""),
            item.get("platform", ""),
            item.get("url", ""),
            timestamp,
            category,
        ])

    # Ensure worksheet has enough rows
    _ensure_worksheet_capacity(worksheet, next_row + len(rows))

    # Batch write in chunks to avoid API payload limits
    total_written = 0
    for chunk_start in range(0, len(rows), GSHEETS_BATCH_SIZE):
        chunk = rows[chunk_start:chunk_start + GSHEETS_BATCH_SIZE]
        start_row = next_row + chunk_start
        end_row = start_row + len(chunk) - 1
        cell_range = f"A{start_row}:E{end_row}"

        _retry_api_call(worksheet.update, cell_range, chunk)
        total_written += len(chunk)

        logger.info(
            f"Batch write: {len(chunk)} rows to '{sheet_name}' "
            f"(rows {start_row}-{end_row}). "
            f"Total: {total_written}/{len(rows)}"
        )

        # Small delay between batches to avoid rate limits
        if chunk_start + GSHEETS_BATCH_SIZE < len(rows):
            time.sleep(1)

    return total_written


def clear_worksheet(spreadsheet_id: str, sheet_name: str):
    """
    Clear all data from a worksheet (keeps headers).

    Args:
        spreadsheet_id: Google Spreadsheet ID.
        sheet_name: Name of the worksheet to clear.
    """
    client = authenticate()
    spreadsheet = get_spreadsheet(client, spreadsheet_id)

    try:
        worksheet = spreadsheet.worksheet(sheet_name)
        _retry_api_call(worksheet.clear)

        # Re-add headers
        headers = ["Username", "Platform", "URL", "Scraped At", "Category"]
        _retry_api_call(worksheet.update, "A1:E1", [headers])
        _retry_api_call(worksheet.format, "A1:E1", {
            "textFormat": {"bold": True},
            "backgroundColor": {"red": 0.56, "green": 0.27, "blue": 1.0},
            "horizontalAlignment": "CENTER",
        })

        logger.info(f"Cleared worksheet '{sheet_name}'.")
    except gspread.exceptions.WorksheetNotFound:
        logger.warning(f"Worksheet '{sheet_name}' not found. Nothing to clear.")


def get_scraped_usernames(spreadsheet_id: str, sheet_name: str) -> set:
    """
    Read all usernames already in the sheet for resume support.

    Args:
        spreadsheet_id: Google Spreadsheet ID.
        sheet_name: Name of the worksheet.

    Returns:
        Set of lowercase usernames.
    """
    try:
        client = authenticate()
        spreadsheet = get_spreadsheet(client, spreadsheet_id)
        worksheet = spreadsheet.worksheet(sheet_name)
        all_values = _retry_api_call(worksheet.get_all_values)

        usernames = set()
        for row in all_values[1:]:  # Skip header
            if row:
                usernames.add(row[0].lower())
        return usernames

    except gspread.exceptions.WorksheetNotFound:
        return set()
    except Exception as e:
        logger.warning(f"Could not read existing usernames: {e}")
        return set()
