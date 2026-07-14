"""Shared config, database and helpers for the X -> Nostr bridge."""
import json
import os
import re
import sqlite3

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "db.sqlite")
CONFIG_PATH = os.environ.get("XNOSTR_CONFIG", os.path.join(BASE, "config.json"))

if not os.path.exists(CONFIG_PATH):
    raise SystemExit(
        f"Config not found: {CONFIG_PATH}\n"
        "Copy config.example.json to config.json and edit it for your accounts."
    )
with open(CONFIG_PATH) as f:
    CONFIG = json.load(f)

# defaults so a minimal config.json works out of the box
CONFIG.setdefault("media_dir", os.path.join(BASE, "media"))
CONFIG.setdefault("accounts_db", os.path.join(BASE, "accounts.db"))
CONFIG.setdefault("poll_interval_seconds", 300)
CONFIG.setdefault("max_post_age_hours", 48)
CONFIG.setdefault("max_attempts", 5)
CONFIG.setdefault("ntfy", {})

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
  tweet_id    TEXT PRIMARY KEY,
  account     TEXT NOT NULL,
  tweet_date  TEXT,
  content     TEXT,
  media_json  TEXT DEFAULT '[]',
  tweet_url   TEXT,
  event_id    TEXT,
  relays_ok   INTEGER DEFAULT 0,
  relays_total INTEGER DEFAULT 0,
  status      TEXT NOT NULL,
  attempts    INTEGER DEFAULT 0,
  error       TEXT,
  source      TEXT DEFAULT 'auto',
  created_at  TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  posted_at   TEXT
);
CREATE TABLE IF NOT EXISTS logs (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  ts      TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  level   TEXT,
  account TEXT,
  message TEXT
);
CREATE TABLE IF NOT EXISTS state (
  key   TEXT PRIMARY KEY,
  value TEXT
);
"""


def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    # migration: add 'source' to pre-existing databases
    cols = [r[1] for r in conn.execute("PRAGMA table_info(posts)").fetchall()]
    if "source" not in cols:
        conn.execute("ALTER TABLE posts ADD COLUMN source TEXT DEFAULT 'auto'")
        conn.commit()
    return conn


def set_state(conn, key, value):
    conn.execute(
        "INSERT INTO state(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
    conn.commit()


def get_state(conn, key, default=None):
    row = conn.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def log(conn, level, account, message):
    conn.execute(
        "INSERT INTO logs(level,account,message) VALUES(?,?,?)",
        (level, account, str(message)[:2000]),
    )
    conn.execute(
        "DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT 2000)"
    )
    conn.commit()


def clean_tweet_text(tweet):
    """Expand t.co links to real URLs and strip the trailing media link."""
    text = tweet.rawContent or ""
    for link in (getattr(tweet, "links", None) or []):
        if link.tcourl and link.url:
            text = text.replace(link.tcourl, link.url)
    has_media = bool(
        tweet.media and (tweet.media.photos or tweet.media.videos or tweet.media.animated)
    )
    if has_media:
        text = re.sub(r"\s*https://t\.co/\w+\s*$", "", text)
    return text.strip()


def is_original_post(tweet):
    """Only the account's own standalone posts: no RTs, replies or quotes."""
    if getattr(tweet, "retweetedTweet", None) is not None:
        return False
    if getattr(tweet, "inReplyToTweetId", None) is not None:
        return False
    if getattr(tweet, "quotedTweet", None) is not None:
        return False
    return True
