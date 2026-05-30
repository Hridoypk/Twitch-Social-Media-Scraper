"""
threads.py - Parallel Multi-Category Scraping Manager

This module manages up to 5 simultaneous browser sessions, each scraping
a different Twitch category with its own unique browser identity.

HOW IT WORKS:
  1. User selects 1-5 categories (via menu or URLs).
  2. ThreadManager creates a worker thread per category.
  3. Each thread runs scrape_category() with its own browser + identity.
  4. Results flow into a thread-safe WriteQueue.
  5. A single writer thread flushes results to Google Sheets periodically.
  6. A dashboard thread prints live progress every 30 seconds.

WHY THREADS INSTEAD OF PROCESSES:
  - Selenium WebDriver is I/O-bound (waiting for pages to load).
  - Python threads are perfect for I/O-bound workloads (GIL doesn't matter).
  - Threads share memory (simpler result collection + write queue).
  - Lower memory overhead than spawning separate processes.

WHAT THE USER NEEDS TO KNOW:
  - Each browser uses ~300-500MB RAM. 5 threads = ~1.5-2.5GB.
  - Threads start with a stagger delay (10s between each) to avoid detection spikes.
  - Each thread has its own thermal manager (independent speed control).
  - Ctrl+C stops all threads gracefully and saves all collected results.
  - Use --threads N to control how many browsers run simultaneously (1-5).
"""

import queue
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

from config import (
    MAX_THREADS,
    STAGGER_DELAY,
    WRITE_QUEUE_FLUSH_INTERVAL,
)
from scraper import scrape_category
from sheets import write_results

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# Data Structures
# ─────────────────────────────────────────────

@dataclass
class ThreadResult:
    """
    Results from a single scraping thread.

    Attributes:
        category_url: The Twitch category URL that was scraped.
        category_name: Human-readable name (e.g., "Just Chatting").
        thread_id: Which thread number (1-5).
        results: List of social link dicts.
        streamers_processed: How many streamers were visited.
        errors: How many errors occurred.
        duration_seconds: How long this thread ran.
        status: "completed", "failed", or "interrupted".
    """
    category_url: str
    category_name: str
    thread_id: int
    results: list = field(default_factory=list)
    streamers_processed: int = 0
    errors: int = 0
    duration_seconds: float = 0.0
    status: str = "pending"


@dataclass
class _ThreadProgress:
    """Live progress state for a single thread (updated by the worker)."""
    thread_id: int
    category_name: str
    status: str = "starting"     # starting, running, completed, failed
    streamers_done: int = 0
    streamers_total: int = 0
    links_found: int = 0
    current_streamer: str = ""


# ─────────────────────────────────────────────
# Write Queue
# ─────────────────────────────────────────────

class WriteQueue:
    """
    Thread-safe queue that batches writes to Google Sheets.

    Multiple scraper threads push results here. A single background
    writer thread periodically flushes them to Google Sheets.
    This prevents API rate limit issues.

    Usage:
        wq = WriteQueue(spreadsheet_id)
        wq.start()                              # Start writer thread
        wq.put(results, "Sheet1", "Valorant")   # Called by scraper threads
        wq.flush()                              # Force immediate write
        wq.stop()                               # Stop writer thread
    """

    def __init__(self, spreadsheet_id: str, flush_interval: float = None,
                 deduplicate: bool = True):
        self._spreadsheet_id = spreadsheet_id
        self._flush_interval = flush_interval or WRITE_QUEUE_FLUSH_INTERVAL
        self._deduplicate = deduplicate
        self._queue = queue.Queue()
        self._stop_event = threading.Event()
        self._writer_thread = None
        self._total_written = 0
        self._total_failed = 0
        self._lock = threading.Lock()

    def start(self):
        """Start the background writer thread."""
        self._writer_thread = threading.Thread(
            target=self._writer_loop, daemon=True, name="WriteQueue"
        )
        self._writer_thread.start()
        logger.info(f"Write queue started (flush every {self._flush_interval}s)")

    def stop(self):
        """Stop the writer thread and flush remaining items."""
        self._stop_event.set()
        self.flush()  # Final flush
        if self._writer_thread and self._writer_thread.is_alive():
            self._writer_thread.join(timeout=30)

    def put(self, data: list[dict], sheet_name: str, category: str):
        """
        Add results to the write queue.

        Args:
            data: List of result dicts from a scraper thread.
            sheet_name: Target worksheet name.
            category: Category name for the 'Category' column.
        """
        if data:
            self._queue.put({
                "data": data,
                "sheet_name": sheet_name,
                "category": category,
                "timestamp": datetime.now().isoformat(),
            })

    def flush(self):
        """Force immediate write of all queued items."""
        items = []
        while not self._queue.empty():
            try:
                items.append(self._queue.get_nowait())
            except queue.Empty:
                break

        if not items:
            return

        # Group by sheet_name for efficient batch writes
        by_sheet = {}
        for item in items:
            key = item["sheet_name"]
            if key not in by_sheet:
                by_sheet[key] = {"data": [], "category": item["category"]}
            by_sheet[key]["data"].extend(item["data"])

        for sheet_name, group in by_sheet.items():
            try:
                rows = write_results(
                    spreadsheet_id=self._spreadsheet_id,
                    sheet_name=sheet_name,
                    data=group["data"],
                    category=group["category"],
                    deduplicate=self._deduplicate,
                )
                with self._lock:
                    self._total_written += rows
                logger.info(
                    f"[QUEUE] Flushed {rows} rows to '{sheet_name}' "
                    f"(total: {self._total_written})"
                )
            except Exception as e:
                with self._lock:
                    self._total_failed += len(group["data"])
                logger.error(f"[QUEUE] Failed to write to '{sheet_name}': {e}")

    def _writer_loop(self):
        """Background loop: flush queue periodically."""
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=self._flush_interval)
            if not self._queue.empty():
                self.flush()

    def get_stats(self) -> dict:
        """Get queue statistics."""
        return {
            "pending": self._queue.qsize(),
            "total_written": self._total_written,
            "total_failed": self._total_failed,
        }


# ─────────────────────────────────────────────
# Thread Manager
# ─────────────────────────────────────────────

class ThreadManager:
    """
    Manages up to MAX_THREADS concurrent scraping sessions.

    Each thread:
      - Gets a unique browser identity (no two threads share the same one).
      - Creates its own Chrome browser.
      - Runs scrape_category() independently.
      - Has its own ThermalManager.
      - Saves its own state file.

    Usage:
        manager = ThreadManager(
            categories=[("Just Chatting", url1), ("Valorant", url2)],
            max_per_thread=50,
            headless=True,
            spreadsheet_id="...",
            sheet_per_category=True,
        )
        results = manager.start_all()
    """

    def __init__(self, categories: list[tuple[str, str]],
                 max_per_thread: int = None,
                 headless: bool = True,
                 spreadsheet_id: str = None,
                 default_sheet: str = "Sheet1",
                 sheet_per_category: bool = True,
                 deduplicate: bool = True,
                 already_scraped: set = None):
        """
        Args:
            categories: List of (name, url) tuples. Max 5.
            max_per_thread: Max streamers per category.
            headless: Run browsers in headless mode.
            spreadsheet_id: Google Spreadsheet ID.
            default_sheet: Default sheet name if not per-category.
            sheet_per_category: If True, each category writes to its own tab.
            deduplicate: Enable deduplication.
            already_scraped: Set of usernames to skip across all threads.
        """
        if len(categories) > MAX_THREADS:
            logger.warning(
                f"Requested {len(categories)} categories but max is {MAX_THREADS}. "
                f"Truncating to first {MAX_THREADS}."
            )
            categories = categories[:MAX_THREADS]

        self._categories = categories
        self._max_per_thread = max_per_thread
        self._headless = headless
        self._spreadsheet_id = spreadsheet_id
        self._default_sheet = default_sheet
        self._sheet_per_category = sheet_per_category
        self._deduplicate = deduplicate
        self._already_scraped = already_scraped or set()

        # Thread management
        self._threads: list[threading.Thread] = []
        self._results: list[ThreadResult] = []
        self._progress: dict[int, _ThreadProgress] = {}
        self._stop_event = threading.Event()
        self._results_lock = threading.Lock()

        # Write queue
        self._write_queue = WriteQueue(
            spreadsheet_id=spreadsheet_id,
            deduplicate=deduplicate,
        )

    def start_all(self) -> list[ThreadResult]:
        """
        Launch all threads with staggered starts and wait for completion.

        Returns:
            List of ThreadResult objects (one per category).
        """
        num_threads = len(self._categories)
        logger.info(f"\nStarting {num_threads} parallel threads...\n")

        # Start the write queue
        self._write_queue.start()

        # Start the dashboard printer
        dashboard_thread = threading.Thread(
            target=self._dashboard_loop, daemon=True, name="Dashboard"
        )
        dashboard_thread.start()

        # Launch workers with stagger delay
        for i, (cat_name, cat_url) in enumerate(self._categories):
            thread_id = i + 1

            # Determine sheet name
            if self._sheet_per_category:
                sheet_name = cat_name.replace(" ", "")
            else:
                sheet_name = self._default_sheet

            progress = _ThreadProgress(
                thread_id=thread_id,
                category_name=cat_name,
            )
            self._progress[thread_id] = progress

            t = threading.Thread(
                target=self._worker,
                args=(thread_id, cat_name, cat_url, sheet_name, progress),
                name=f"Thread-{thread_id}-{cat_name}",
                daemon=True,
            )
            self._threads.append(t)
            t.start()

            logger.info(f"  Thread {thread_id}: {cat_name} -> sheet '{sheet_name}'")

            # Stagger to avoid detection spike
            if i < num_threads - 1:
                logger.info(f"  Waiting {STAGGER_DELAY}s before next thread...")
                time.sleep(STAGGER_DELAY)

        # Wait for all threads to complete
        logger.info(f"\nAll {num_threads} threads launched. Waiting for completion...\n")

        for t in self._threads:
            t.join()

        # Final flush of write queue
        self._write_queue.stop()
        self._stop_event.set()

        return self._results

    def _worker(self, thread_id: int, cat_name: str, cat_url: str,
                sheet_name: str, progress: _ThreadProgress):
        """
        Worker function for a single scraping thread.

        Runs scrape_category() and pushes results to the write queue.
        """
        start_time = time.time()
        progress.status = "running"

        result = ThreadResult(
            category_url=cat_url,
            category_name=cat_name,
            thread_id=thread_id,
        )

        try:
            logger.info(f"[Thread {thread_id}] Starting: {cat_name}")

            # Each thread gets its own copy of already_scraped
            thread_scraped = self._already_scraped.copy()

            # Run the existing scrape_category function
            links = scrape_category(
                category_url=cat_url,
                max_streamers=self._max_per_thread,
                headless=self._headless,
                already_scraped=thread_scraped,
                sheet_name=sheet_name,
            )

            result.results = links
            result.streamers_processed = len(set(l["username"] for l in links)) if links else 0
            result.status = "completed"
            progress.status = "completed"
            progress.links_found = len(links)

            # Push results to write queue
            if links:
                self._write_queue.put(
                    data=links,
                    sheet_name=sheet_name,
                    category=cat_name,
                )

            logger.info(
                f"[Thread {thread_id}] DONE: {cat_name} - "
                f"{len(links)} links from {result.streamers_processed} streamers"
            )

        except Exception as e:
            result.status = "failed"
            result.errors = 1
            progress.status = "failed"
            logger.error(f"[Thread {thread_id}] FAILED: {cat_name} - {e}")

        finally:
            result.duration_seconds = time.time() - start_time
            with self._results_lock:
                self._results.append(result)

    def _dashboard_loop(self):
        """Print a live status dashboard every 30 seconds."""
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=30)
            if self._stop_event.is_set():
                break
            self._print_dashboard()

    def _print_dashboard(self):
        """Print current status of all threads."""
        queue_stats = self._write_queue.get_stats()

        lines = ["\n[PARALLEL STATUS]"]
        for tid, p in sorted(self._progress.items()):
            status_icon = {
                "starting": "...",
                "running": ">>>",
                "completed": "[OK]",
                "failed": "[X]",
            }.get(p.status, "?")

            lines.append(
                f"  {status_icon} Thread {p.thread_id}: {p.category_name:<20} "
                f"| {p.links_found} links | {p.status}"
            )

        lines.append(
            f"  Queue: {queue_stats['pending']} pending | "
            f"{queue_stats['total_written']} written | "
            f"{queue_stats['total_failed']} failed"
        )

        logger.info("\n".join(lines))

    def get_summary(self) -> str:
        """Generate a formatted summary of all thread results."""
        total_links = sum(len(r.results) for r in self._results)
        total_streamers = sum(r.streamers_processed for r in self._results)
        total_errors = sum(r.errors for r in self._results)
        total_time = max((r.duration_seconds for r in self._results), default=0)
        queue_stats = self._write_queue.get_stats()

        lines = [
            f"{'='*60}",
            f"  PARALLEL SCRAPING COMPLETE",
            f"{'='*60}",
            f"  Threads used       : {len(self._results)}",
            f"  Total social links : {total_links}",
            f"  Total streamers    : {total_streamers}",
            f"  Total errors       : {total_errors}",
            f"  Wall clock time    : {int(total_time // 60)}m {int(total_time % 60)}s",
            f"  Rows written       : {queue_stats['total_written']}",
            f"  Write failures     : {queue_stats['total_failed']}",
            f"{'='*60}",
            f"  Per-thread results:",
        ]

        for r in sorted(self._results, key=lambda x: x.thread_id):
            status = "[OK]" if r.status == "completed" else "[FAILED]"
            mins = int(r.duration_seconds // 60)
            secs = int(r.duration_seconds % 60)
            lines.append(
                f"    {status} Thread {r.thread_id}: {r.category_name:<20} "
                f"| {len(r.results):>3} links | {mins}m {secs}s"
            )

        lines.append(f"{'='*60}")
        return "\n".join(lines)
