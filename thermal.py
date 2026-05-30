"""
thermal.py - Temperature / Throttle Management System v3.1

Monitors scraping "temperature" and auto-adjusts speed to avoid detection.
Think of it like a CPU cooler: run too hot and you need to throttle down.

v3.1 IMPROVEMENTS OVER v3.0:
  - Escalating cooldowns: each consecutive cooldown gets longer (not fixed 60s)
  - Latency tracking: monitors page load speed as a throttling signal
  - Memory usage monitoring: warns when browser is consuming too much RAM
  - Graduated recovery: recovers faster after successful streaks
  - Statistics export for end-of-run summaries

TEMPERATURE LEVELS:
  - COLD   (0-2) : Max delays (15s). Recovering from failures.
  - COOL   (3-4) : Above-normal delays. Cautious pace.
  - NORMAL (5-6) : Standard delays (2s). Everything is fine.
  - WARM   (7-8) : Slightly faster (1s). Good success streak.
  - HOT    (9-10): Too aggressive. Auto-triggers cooldown.

WHAT THE USER NEEDS TO KNOW:
  - It works automatically. No configuration needed.
  - "COOLING DOWN" means Twitch is throttling - the script handles it.
  - Cooldowns get LONGER if the problem persists (30s -> 60s -> 120s -> 240s).
  - Check the thermal stats in the summary at the end of each run.
"""

import os
import time
import logging
from dataclasses import dataclass, field
from collections import deque

logger = logging.getLogger(__name__)


def _get_process_memory_mb() -> float:
    """
    Get the current Python process memory usage in megabytes.

    Uses os-specific methods. Returns 0.0 if unavailable.
    This helps detect memory leaks during long scraping sessions.
    """
    try:
        import psutil
        process = psutil.Process(os.getpid())
        return process.memory_info().rss / (1024 * 1024)
    except ImportError:
        # psutil not installed - try OS fallback
        try:
            # Windows: use ctypes
            import ctypes
            kernel32 = ctypes.windll.kernel32
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), ctypes.sizeof(counters)
            )
            return counters.WorkingSetSize / (1024 * 1024)
        except Exception:
            return 0.0
    except Exception:
        return 0.0


@dataclass
class ThermalManager:
    """
    Manages scraping "temperature" to avoid detection and throttling.

    Think of it like a car engine: run too hot and you need to cool down.
    This class automatically adjusts scraping speed based on:
      1. Success/failure rates (main signal)
      2. Page load latency (secondary signal - slow pages = possible throttle)
      3. Memory usage (triggers browser restarts when high)

    Attributes:
        base_delay: Normal delay between requests (seconds).
        min_delay: Absolute minimum delay (seconds).
        max_delay: Maximum delay during heavy cooldown (seconds).
        cooldown_pause: Initial cooldown pause duration (seconds).
        window_size: How many recent requests to track.
        memory_warn_mb: Warn when process exceeds this memory (MB).
    """

    base_delay: float = 2.0
    min_delay: float = 1.0
    max_delay: float = 15.0
    cooldown_pause: float = 30.0    # Starts at 30s, escalates
    window_size: int = 20
    memory_warn_mb: float = 800.0   # Warn above 800 MB

    # Internal state
    _temperature: float = field(default=5.0, init=False)
    _consecutive_failures: int = field(default=0, init=False)
    _consecutive_successes: int = field(default=0, init=False)
    _history: deque = field(default_factory=lambda: deque(maxlen=20), init=False)
    _total_requests: int = field(default=0, init=False)
    _total_failures: int = field(default=0, init=False)
    _total_successes: int = field(default=0, init=False)
    _cooldowns_triggered: int = field(default=0, init=False)
    _current_cooldown_duration: float = field(default=0.0, init=False)
    _total_cooldown_time: float = field(default=0.0, init=False)
    _latencies: deque = field(default_factory=lambda: deque(maxlen=10), init=False)
    _peak_memory_mb: float = field(default=0.0, init=False)
    _start_time: float = field(default_factory=time.time, init=False)

    def __post_init__(self):
        self._current_cooldown_duration = self.cooldown_pause

    def record_success(self, latency: float = 0.0):
        """
        Record a successful request.

        Args:
            latency: How long the page load took (seconds). Optional.
                     If provided, helps detect slow responses (throttling signal).
        """
        self._history.append(True)
        self._total_requests += 1
        self._total_successes += 1
        self._consecutive_successes += 1
        self._consecutive_failures = 0

        if latency > 0:
            self._latencies.append(latency)

        # Warm up gradually
        if self._temperature < 5.0:
            # Recover faster after long success streaks
            recovery_boost = min(0.1 * self._consecutive_successes, 0.5)
            self._temperature = min(5.0, self._temperature + 0.3 + recovery_boost)

        # If we get 10+ successes in a row, we can be slightly warmer
        if self._consecutive_successes >= 10 and self._temperature < 7.0:
            self._temperature = min(7.0, self._temperature + 0.1)

        # Reset escalation after sustained success
        if self._consecutive_successes >= 15:
            self._current_cooldown_duration = self.cooldown_pause

    def record_failure(self, latency: float = 0.0):
        """
        Record a failed request. Cools down temperature.

        Args:
            latency: How long the attempt took before failing (seconds).
        """
        self._history.append(False)
        self._total_requests += 1
        self._total_failures += 1
        self._consecutive_failures += 1
        self._consecutive_successes = 0

        if latency > 0:
            self._latencies.append(latency)

        # Cool down more aggressively with consecutive failures
        cool_amount = 0.5 * self._consecutive_failures
        self._temperature = max(0.0, self._temperature - cool_amount)

        if self._consecutive_failures >= 3:
            logger.warning(
                f"[THERMAL] {self._consecutive_failures} consecutive failures. "
                f"Temperature: {self._temperature:.1f}/10"
            )

    def get_delay(self) -> float:
        """
        Calculate the recommended delay before the next request.

        Factors in:
          - Current temperature
          - Average latency (slow pages = increase delay further)

        Returns:
            Delay in seconds.
        """
        # Base delay from temperature
        if self._temperature <= 2:
            delay = self.max_delay
        elif self._temperature <= 4:
            ratio = (self._temperature - 2) / 2
            delay = self.max_delay - (ratio * (self.max_delay - self.base_delay))
        elif self._temperature <= 6:
            delay = self.base_delay
        else:
            delay = self.min_delay

        # Latency adjustment: if pages are loading slow, add extra delay
        # (slow responses often mean the server is throttling)
        avg_latency = self._get_avg_latency()
        if avg_latency > 8.0:
            delay += 3.0  # Pages taking 8s+ = definite throttling
        elif avg_latency > 5.0:
            delay += 1.0  # Slightly slow = small extra buffer

        return delay

    def check_and_cooldown(self) -> bool:
        """
        Check if we're critically overheated and need a long cooldown pause.

        v3.1: ESCALATING COOLDOWNS
          - 1st cooldown: 30s
          - 2nd cooldown: 60s (doubled)
          - 3rd cooldown: 120s (doubled again)
          - Max: 240s (4 minutes)

        Returns:
            True if a cooldown was triggered, False otherwise.
        """
        success_rate = self._get_success_rate()

        should_cooldown = (
            self._consecutive_failures >= 5
            or (len(self._history) >= 10 and success_rate < 0.4)
        )

        if should_cooldown:
            self._cooldowns_triggered += 1

            # ESCALATING COOLDOWN: doubles each time, capped at 240s
            pause = min(self._current_cooldown_duration, 240.0)

            logger.warning(
                f"\n[THERMAL] COOLING DOWN - Pausing for {pause:.0f}s "
                f"(escalation #{self._cooldowns_triggered})"
                f"\n  Consecutive failures: {self._consecutive_failures}"
                f"\n  Success rate: {success_rate:.0%}"
                f"\n  Avg latency: {self._get_avg_latency():.1f}s"
                f"\n  Cooldowns so far: {self._cooldowns_triggered}"
                f"\n  Next cooldown will be: {min(pause * 2, 240):.0f}s"
                f"\n  The script will resume automatically.\n"
            )

            time.sleep(pause)
            self._total_cooldown_time += pause

            # Escalate for next time
            self._current_cooldown_duration = min(pause * 2, 240.0)

            # Reset to cool (not normal)
            self._temperature = 3.0
            self._consecutive_failures = 0
            return True

        return False

    def check_memory(self) -> bool:
        """
        Check if memory usage is too high and warn.

        Returns True if memory exceeds the warning threshold.
        This is informational - the scraper uses this to decide
        whether to restart the browser sooner.
        """
        mem_mb = _get_process_memory_mb()
        if mem_mb > 0:
            self._peak_memory_mb = max(self._peak_memory_mb, mem_mb)
            if mem_mb > self.memory_warn_mb:
                logger.warning(
                    f"[THERMAL] High memory: {mem_mb:.0f}MB "
                    f"(threshold: {self.memory_warn_mb:.0f}MB). "
                    f"Consider browser restart."
                )
                return True
        return False

    # ── Statistics ──

    def _get_success_rate(self) -> float:
        if not self._history:
            return 1.0
        return sum(1 for x in self._history if x) / len(self._history)

    def _get_avg_latency(self) -> float:
        if not self._latencies:
            return 0.0
        return sum(self._latencies) / len(self._latencies)

    def get_stats(self) -> dict:
        """
        Get comprehensive thermal statistics for logging/display.

        Includes temperature, rates, timings, and memory info.
        """
        elapsed = time.time() - self._start_time
        return {
            "temperature": round(self._temperature, 1),
            "level": self._get_level_name(),
            "success_rate": f"{self._get_success_rate():.0%}",
            "total_requests": self._total_requests,
            "total_successes": self._total_successes,
            "total_failures": self._total_failures,
            "consecutive_failures": self._consecutive_failures,
            "consecutive_successes": self._consecutive_successes,
            "cooldowns_triggered": self._cooldowns_triggered,
            "total_cooldown_time": f"{self._total_cooldown_time:.0f}s",
            "current_delay": f"{self.get_delay():.1f}s",
            "avg_latency": f"{self._get_avg_latency():.1f}s",
            "peak_memory_mb": f"{self._peak_memory_mb:.0f}MB",
            "uptime": f"{elapsed:.0f}s",
        }

    def _get_level_name(self) -> str:
        if self._temperature <= 2:
            return "COLD"
        elif self._temperature <= 4:
            return "COOL"
        elif self._temperature <= 6:
            return "NORMAL"
        elif self._temperature <= 8:
            return "WARM"
        else:
            return "HOT"

    def log_status(self):
        """Log current thermal status at INFO level."""
        stats = self.get_stats()
        logger.info(
            f"[THERMAL] Temp: {stats['temperature']}/10 ({stats['level']}) | "
            f"Rate: {stats['success_rate']} | "
            f"Delay: {stats['current_delay']} | "
            f"Latency: {stats['avg_latency']} | "
            f"Reqs: {stats['total_requests']} | "
            f"Mem: {stats['peak_memory_mb']}"
        )

    def get_summary(self) -> str:
        """
        Get a multi-line summary for end-of-run display.

        Returns a formatted string suitable for printing.
        """
        stats = self.get_stats()
        return (
            f"  Temperature        : {stats['temperature']}/10 ({stats['level']})\n"
            f"  Success rate       : {stats['success_rate']}\n"
            f"  Total requests     : {stats['total_requests']} "
            f"({stats['total_successes']} ok, {stats['total_failures']} failed)\n"
            f"  Avg page latency   : {stats['avg_latency']}\n"
            f"  Cooldowns triggered: {stats['cooldowns_triggered']} "
            f"({stats['total_cooldown_time']} total)\n"
            f"  Peak memory        : {stats['peak_memory_mb']}\n"
            f"  Session uptime     : {stats['uptime']}"
        )
