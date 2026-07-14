"""Manual repost: publish any tweet to a chosen Nostr account (dashboard-driven).

Manual posts use a synthetic primary key (`manual:<account>:<tweetid>`) so they
never interfere with the poller's automatic dedup, and can target any of the
configured accounts regardless of which X account the tweet came from.
"""
from nostr_sdk import Keys

from common import clean_tweet_text, log
from publisher import build_note_content, download_and_rehost, media_summary, publish_note


async def publish_manual(conn, tweet, account_cfg, nsec):
    username = account_cfg["x_username"]
    src_username = tweet.user.username
    tweet_url = f"https://x.com/{src_username}/status/{tweet.id}"
    db_key = f"manual:{username.lower()}:{tweet.id}"

    media_items = await download_and_rehost(tweet)
    text = clean_tweet_text(tweet)
    content = build_note_content(text, media_items)
    if not content:
        raise ValueError("That tweet has no text or media to publish.")

    hashtags = list(getattr(tweet, "hashtags", None) or [])
    event_id, ok, total = await publish_note(nsec, content, media_items, hashtags, tweet_url)
    status = "posted" if ok > 0 else "failed"

    conn.execute(
        """INSERT INTO posts(tweet_id, account, tweet_date, content, media_json, tweet_url,
             event_id, relays_ok, relays_total, status, attempts, source, posted_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,1,'manual',strftime('%Y-%m-%dT%H:%M:%SZ','now'))
           ON CONFLICT(tweet_id) DO UPDATE SET content=excluded.content,
             media_json=excluded.media_json, event_id=excluded.event_id,
             relays_ok=excluded.relays_ok, relays_total=excluded.relays_total,
             status=excluded.status, attempts=posts.attempts+1, error=NULL,
             posted_at=excluded.posted_at""",
        (db_key, username, tweet.date.isoformat(), content, media_summary(media_items),
         tweet_url, event_id, ok, total, status),
    )
    conn.commit()
    log(conn, "INFO", username, f"manual repost {tweet.id} -> {event_id} ({ok}/{total} relays)")

    npub = Keys.parse(nsec).public_key().to_bech32()
    if ok == 0:
        raise RuntimeError("No relay accepted the note. Try again in a minute.")
    return {
        "status": status,
        "event_id": event_id,
        "relays_ok": ok,
        "relays_total": total,
        "npub": npub,
        "media_count": len(media_items),
        "account": username,
    }
