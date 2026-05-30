"""
irc.py - Twitch IRC Chat Ingestion Module (v7.0)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Anonymous Read-Only • Zero Cost • No Limits • Real-Time

PROTOCOL:
  Connects to Twitch's IRC backend (irc.chat.twitch.tv:6697 SSL)
  using anonymous "justinfan" authentication (no account needed).

CAPABILITIES (IRCv3):
  twitch.tv/membership  → JOIN/PART events (who enters/leaves)
  twitch.tv/tags        → User badges, subscriber tier, timestamps
  twitch.tv/commands    → USERNOTICE, CLEARCHAT, ROOMSTATE, etc.

DATA EXTRACTED PER MESSAGE:
  - username, display_name, user_id
  - message text, emotes
  - badges (broadcaster, moderator, subscriber, vip, etc.)
  - subscriber tier (1/2/3), months subscribed
  - timestamp (tmi-sent-ts, millisecond precision)
  - message_id, room_id, color

USAGE:
  from irc import TwitchIRC

  irc = TwitchIRC()
  irc.join("xqc")
  for msg in irc.listen(duration=60):
      print(f"[{msg['badges']}] {msg['username']}: {msg['text']}")

  # Or collect and export:
  messages = irc.collect("pokimane", duration=120)
  irc.export_csv(messages, "pokimane_chat.csv")

COMPLIANCE:
  - Uses anonymous read-only connection (no password)
  - Only reads publicly visible chat messages
  - Respects PING/PONG keepalive protocol
  - No message sending, no moderation actions
"""

import csv
import json
import logging
import os
import random
import re
import socket
import ssl
import threading
import time
from collections import deque
from datetime import datetime

from config import (
    IRC_HOST,
    IRC_PORT_SSL,
    IRC_PORT_PLAIN,
    IRC_NICK_PREFIX,
    IRC_CAPABILITIES,
    IRC_RECONNECT_DELAY,
    IRC_MAX_RECONNECTS,
    IRC_MESSAGE_BUFFER,
    CSV_BACKUP_DIR,
)

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# IRC Message Parser
# ─────────────────────────────────────────────

def _parse_tags(raw_tags: str) -> dict:
    """
    Parse IRCv3 tags string into a dict.

    Example input: 
      @badge-info=subscriber/24;badges=subscriber/3024;color=#FF0000;...
    """
    tags = {}
    for pair in raw_tags.lstrip("@").split(";"):
        if "=" in pair:
            key, _, value = pair.partition("=")
            tags[key] = value.replace("\\s", " ").replace("\\n", "\n")
        else:
            tags[pair] = ""
    return tags


def _parse_badges(badge_str: str) -> list[str]:
    """
    Parse badge string into a list.

    Example: "broadcaster/1,subscriber/24,premium/1" → ["broadcaster", "subscriber", "premium"]
    """
    if not badge_str:
        return []
    return [b.split("/")[0] for b in badge_str.split(",") if b]


def parse_irc_message(raw_line: str) -> dict | None:
    """
    Parse a single raw IRC line into a structured message dict.

    Handles PRIVMSG (chat messages), USERNOTICE (subs/raids),
    CLEARCHAT, ROOMSTATE, and system messages.

    Returns:
        Dict with keys: type, username, display_name, user_id, text,
        badges, badge_list, subscriber_tier, color, timestamp,
        message_id, room_id, channel, emotes, raw
        
        Or None if the line is not a parseable message.
    """
    if not raw_line or raw_line.startswith("PING"):
        return None

    tags = {}
    prefix = ""
    command = ""
    params = ""

    rest = raw_line

    # Parse tags
    if rest.startswith("@"):
        tag_end = rest.index(" ")
        tags = _parse_tags(rest[:tag_end])
        rest = rest[tag_end + 1:]

    # Parse prefix
    if rest.startswith(":"):
        prefix_end = rest.index(" ")
        prefix = rest[1:prefix_end]
        rest = rest[prefix_end + 1:]

    # Parse command and params
    if " :" in rest:
        cmd_part, _, trailing = rest.partition(" :")
        parts = cmd_part.split(" ")
        command = parts[0]
        params = " ".join(parts[1:])
        text = trailing
    else:
        parts = rest.split(" ")
        command = parts[0]
        params = " ".join(parts[1:])
        text = ""

    # Only process chat-relevant commands
    if command not in ("PRIVMSG", "USERNOTICE", "CLEARCHAT", "ROOMSTATE", "WHISPER"):
        return None

    # Extract username from prefix (nick!user@host)
    username = prefix.split("!")[0] if "!" in prefix else prefix

    # Extract channel from params
    channel = ""
    if params.startswith("#"):
        channel = params.split(" ")[0].lstrip("#")

    # Build structured message
    badge_list = _parse_badges(tags.get("badges", ""))
    timestamp_ms = tags.get("tmi-sent-ts", "")

    try:
        timestamp = datetime.fromtimestamp(int(timestamp_ms) / 1000).isoformat() if timestamp_ms else ""
    except (ValueError, OSError):
        timestamp = ""

    # Subscriber tier from badge-info
    sub_tier = 0
    badge_info = tags.get("badge-info", "")
    if "subscriber/" in badge_info:
        try:
            sub_tier = int(badge_info.split("subscriber/")[1].split(";")[0])
        except (ValueError, IndexError):
            pass

    return {
        "type": command,
        "username": tags.get("login", username).lower(),
        "display_name": tags.get("display-name", username),
        "user_id": tags.get("user-id", ""),
        "text": text.strip(),
        "badges": tags.get("badges", ""),
        "badge_list": badge_list,
        "subscriber_months": sub_tier,
        "color": tags.get("color", ""),
        "timestamp": timestamp,
        "timestamp_ms": timestamp_ms,
        "message_id": tags.get("id", ""),
        "room_id": tags.get("room-id", ""),
        "channel": channel,
        "emotes": tags.get("emotes", ""),
        "msg_type": tags.get("msg-id", ""),  # sub, resub, raid, etc.
        "raw": raw_line,
    }


# ─────────────────────────────────────────────
# IRC Client
# ─────────────────────────────────────────────

class TwitchIRC:
    """
    Anonymous read-only Twitch IRC client.

    Connects via SSL to irc.chat.twitch.tv:6697 using the
    justinfan{random} anonymous authentication method.

    No Twitch account, API key, or OAuth token required.
    """

    def __init__(self):
        self._sock = None
        self._buffer = ""
        self._channels = set()
        self._running = False
        self._messages = deque(maxlen=IRC_MESSAGE_BUFFER)
        self._lock = threading.Lock()
        self._reconnect_count = 0
        self._nick = f"{IRC_NICK_PREFIX}{random.randint(10000, 99999)}"

    def connect(self) -> bool:
        """
        Establish SSL connection to Twitch IRC.

        Authenticates anonymously using justinfan nickname.
        Requests IRCv3 capabilities for rich metadata.

        Returns:
            True if connected successfully, False otherwise.
        """
        try:
            # Create SSL socket
            raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            raw_sock.settimeout(15)
            context = ssl.create_default_context()
            self._sock = context.wrap_socket(raw_sock, server_hostname=IRC_HOST)
            self._sock.connect((IRC_HOST, IRC_PORT_SSL))

            logger.info(f"  Connected to {IRC_HOST}:{IRC_PORT_SSL} (SSL)")

            # Request IRCv3 capabilities
            caps = " ".join(IRC_CAPABILITIES)
            self._send(f"CAP REQ :{caps}")

            # Anonymous authentication (no password needed)
            self._send(f"NICK {self._nick}")

            # Read welcome messages
            for _ in range(10):
                line = self._recv_line()
                if not line:
                    break
                if "Welcome" in line or "001" in line:
                    logger.info(f"  Authenticated as {self._nick} (anonymous read-only)")
                    self._reconnect_count = 0
                    return True
                if "NOTICE" in line and "failed" in line.lower():
                    logger.error(f"  IRC auth failed: {line}")
                    return False

            logger.info(f"  IRC connected (no explicit welcome, proceeding)")
            return True

        except ssl.SSLError as e:
            logger.warning(f"  SSL error, trying plain connection: {e}")
            return self._connect_plain()
        except Exception as e:
            logger.error(f"  IRC connection failed: {e}")
            return False

    def _connect_plain(self) -> bool:
        """Fallback: connect without SSL on port 6667."""
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._sock.settimeout(15)
            self._sock.connect((IRC_HOST, IRC_PORT_PLAIN))

            caps = " ".join(IRC_CAPABILITIES)
            self._send(f"CAP REQ :{caps}")
            self._send(f"NICK {self._nick}")

            time.sleep(2)
            logger.info(f"  Connected to {IRC_HOST}:{IRC_PORT_PLAIN} (plain)")
            return True
        except Exception as e:
            logger.error(f"  Plain connection also failed: {e}")
            return False

    def _send(self, message: str):
        """Send a raw IRC command."""
        if self._sock:
            self._sock.sendall(f"{message}\r\n".encode("utf-8"))

    def _recv_line(self) -> str | None:
        """Receive a single line from the IRC socket."""
        try:
            while "\r\n" not in self._buffer:
                chunk = self._sock.recv(4096).decode("utf-8", errors="replace")
                if not chunk:
                    return None
                self._buffer += chunk

            line, _, self._buffer = self._buffer.partition("\r\n")
            return line
        except socket.timeout:
            return None
        except Exception:
            return None

    def join(self, channel: str):
        """
        Join a Twitch channel's chat.

        Args:
            channel: Twitch username (lowercase). Example: "xqc"
        """
        channel = channel.lower().strip()
        if not self._sock:
            if not self.connect():
                logger.error("  Cannot join: not connected")
                return

        self._send(f"JOIN #{channel}")
        self._channels.add(channel)
        logger.info(f"  Joined #{channel}")

    def part(self, channel: str):
        """Leave a channel's chat."""
        channel = channel.lower().strip()
        self._send(f"PART #{channel}")
        self._channels.discard(channel)
        logger.info(f"  Left #{channel}")

    def listen(self, duration: int = 60, callback=None):
        """
        Listen for chat messages for a specified duration.

        Args:
            duration: Seconds to listen (0 = forever until Ctrl+C)
            callback: Optional callable(message_dict) for each message

        Yields:
            Parsed message dicts.
        """
        self._running = True
        start = time.time()
        msg_count = 0

        try:
            while self._running:
                # Check duration
                if duration > 0 and (time.time() - start) >= duration:
                    break

                line = self._recv_line()
                if line is None:
                    time.sleep(0.1)
                    continue

                # PING/PONG keepalive
                if line.startswith("PING"):
                    pong = line.replace("PING", "PONG", 1)
                    self._send(pong)
                    continue

                # Parse message
                msg = parse_irc_message(line)
                if msg and msg["type"] == "PRIVMSG":
                    msg_count += 1
                    with self._lock:
                        self._messages.append(msg)

                    if callback:
                        try:
                            callback(msg)
                        except Exception:
                            pass

                    yield msg

        except KeyboardInterrupt:
            logger.info(f"  Chat monitor stopped ({msg_count} messages)")
        finally:
            self._running = False

    def collect(self, channel: str, duration: int = 60) -> list[dict]:
        """
        Join a channel and collect messages for a duration.

        Args:
            channel: Twitch channel name.
            duration: Seconds to collect.

        Returns:
            List of parsed message dicts.
        """
        self.join(channel)
        time.sleep(1)  # Wait for JOIN to complete

        messages = []
        for msg in self.listen(duration=duration):
            messages.append(msg)

        return messages

    def disconnect(self):
        """Close the IRC connection."""
        self._running = False
        if self._sock:
            try:
                for ch in list(self._channels):
                    self._send(f"PART #{ch}")
                self._send("QUIT")
                self._sock.close()
            except Exception:
                pass
            self._sock = None
            self._channels.clear()
            logger.info("  IRC disconnected")

    # ─────────────────────────────────────────
    # Export Methods
    # ─────────────────────────────────────────

    @staticmethod
    def export_csv(messages: list[dict], filename: str = None) -> str:
        """
        Export collected messages to CSV.

        Args:
            messages: List of message dicts from collect() or listen().
            filename: Output filename (auto-generated if None).

        Returns:
            Path to the saved CSV file.
        """
        if not messages:
            logger.warning("  No messages to export")
            return ""

        os.makedirs(CSV_BACKUP_DIR, exist_ok=True)

        if not filename:
            channel = messages[0].get("channel", "unknown")
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"chat_{channel}_{timestamp}.csv"

        filepath = os.path.join(CSV_BACKUP_DIR, filename)

        fields = [
            "timestamp", "channel", "username", "display_name",
            "text", "badges", "subscriber_months", "color",
            "user_id", "message_id", "msg_type",
        ]

        try:
            with open(filepath, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(messages)
            logger.info(f"  Chat exported: {filepath} ({len(messages)} messages)")
            return filepath
        except Exception as e:
            logger.error(f"  CSV export failed: {e}")
            return ""

    @staticmethod
    def export_json(messages: list[dict], filename: str = None) -> str:
        """Export collected messages to JSON."""
        if not messages:
            return ""

        os.makedirs(CSV_BACKUP_DIR, exist_ok=True)

        if not filename:
            channel = messages[0].get("channel", "unknown")
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"chat_{channel}_{timestamp}.json"

        filepath = os.path.join(CSV_BACKUP_DIR, filename)

        try:
            export_data = {
                "channel": messages[0].get("channel", ""),
                "collected_at": datetime.now().isoformat(),
                "message_count": len(messages),
                "unique_users": len(set(m["username"] for m in messages)),
                "duration_seconds": 0,
                "messages": [
                    {k: v for k, v in m.items() if k != "raw"}
                    for m in messages
                ],
            }

            # Calculate duration
            timestamps = [int(m["timestamp_ms"]) for m in messages if m.get("timestamp_ms")]
            if len(timestamps) >= 2:
                export_data["duration_seconds"] = (max(timestamps) - min(timestamps)) / 1000

            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(export_data, f, indent=2, ensure_ascii=False)
            logger.info(f"  Chat exported: {filepath}")
            return filepath
        except Exception as e:
            logger.error(f"  JSON export failed: {e}")
            return ""

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *args):
        self.disconnect()
"""
Module for high-throughput Twitch IRC chat ingestion.
Provides anonymous read-only access to any public Twitch chat
without requiring an API key or account.
"""
