"""Main loop: poll X accounts and cross-post new original tweets to Nostr."""
import asyncio
import os
import traceback
from datetime import datetime, timedelta, timezone

from dotenv import dotenv_values
from twscrape import API

from common import CONFIG, clean_tweet_text, db, get_state, is_original_post, log, set_state
from notifier import alert, resolve
from publisher import build_note_content, download_and_rehost, media_summary, publish_note

BASE = os.path.dirname(os.path.abspath(__file__))
ENV = dotenv_values(os.path.join(BASE, ".env"))
POLL_INTERVAL = CONFIG["poll_interval_seconds"]
MAX_AGE = timedelta(hours=CONFIG["max_post_age_hours"])
MAX_ATTEMPTS = CONFIG["max_attempts"]
FETCH_LIMIT = 20


def nsec_for(account_cfg):
    nsec = ENV.get(account_cfg["nsec_env"])
    if not nsec:
        raise RuntimeError(f"missing {account_cfg['nsec_env']} in .env")
    return nsec


async def get_uid(api, conn, username):
    key = f"uid_{username.lower()}"
    uid = get_state(conn, key)
    if uid:
        return int(uid)
    user = await api.user_by_login(username)
    if not user:
        raise RuntimeError(f"X user not found: {username}")
    set_state(conn, key, user.id)
    return user.id


async def process_tweet(conn, acct, tweet):
    """Download media, publish to Nostr, record result. Row must already exist."""
    username = acct["x_username"]
    tweet_url = f"https://x.com/{username}/status/{tweet.id}"
    try:
        media_items = await download_and_rehost(tweet)
        text = clean_tweet_text(tweet)
        content = build_note_content(text, media_items)
        if not content:
            conn.execute(
                "UPDATE posts SET status='skipped', error='empty content' WHERE tweet_id=?",
                (str(tweet.id),),
            )
            conn.commit()
            return
        hashtags = list(getattr(tweet, "hashtags", None) or [])
        event_id, ok, total = await publish_note(
            nsec_for(acct), content, media_items, hashtags, tweet_url
        )
        status = "posted" if ok > 0 else "failed"
        conn.execute(
            """UPDATE posts SET content=?, media_json=?, event_id=?, relays_ok=?,
               relays_total=?, status=?, attempts=attempts+1, error=NULL,
               posted_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE tweet_id=?""",
            (content, media_summary(media_items), event_id, ok, total, status, str(tweet.id)),
        )
        conn.commit()
        if ok > 0:
            log(conn, "INFO", username, f"posted {tweet.id} -> {event_id} ({ok}/{total} relays)")
            await resolve(conn, f"publish_{tweet.id}", f"@{username} post published")
        else:
            log(conn, "ERROR", username, f"no relay accepted {tweet.id}")
            await _maybe_alert_publish(conn, username, tweet, tweet_url, "no relay accepted the note")
    except Exception as e:
        conn.execute(
            "UPDATE posts SET status='failed', attempts=attempts+1, error=? WHERE tweet_id=?",
            (f"{type(e).__name__}: {e}"[:500], str(tweet.id)),
        )
        conn.commit()
        log(conn, "ERROR", username, f"tweet {tweet.id}: {traceback.format_exc()[-800:]}")
        await _maybe_alert_publish(conn, username, tweet, tweet_url, f"{type(e).__name__}: {e}")


async def _maybe_alert_publish(conn, username, tweet, tweet_url, err):
    """Alert only once a post has exhausted its retries and still failed."""
    row = conn.execute(
        "SELECT attempts FROM posts WHERE tweet_id=?", (str(tweet.id),)
    ).fetchone()
    if row and row["attempts"] >= MAX_ATTEMPTS:
        await alert(
            conn,
            f"publish_{tweet.id}",
            f"Nostr publish failed for @{username}",
            f"Gave up after {row['attempts']} attempts.\n{tweet_url}\n{err}",
            priority="high",
            tags=["warning"],
        )


async def poll_account(api, conn, acct):
    username = acct["x_username"]
    seeded_key = f"seeded_{username.lower()}"
    first_run = get_state(conn, seeded_key) != "1"
    uid = await get_uid(api, conn, username)

    tweets = []
    async for t in api.user_tweets(uid, limit=FETCH_LIMIT):
        tweets.append(t)

    now = datetime.now(timezone.utc)
    for tweet in sorted(tweets, key=lambda t: t.id):
        if str(tweet.user.username).lower() != username.lower():
            continue
        if not is_original_post(tweet):
            continue
        exists = conn.execute(
            "SELECT 1 FROM posts WHERE tweet_id=?", (str(tweet.id),)
        ).fetchone()
        if exists:
            continue
        tweet_url = f"https://x.com/{username}/status/{tweet.id}"
        too_old = (now - tweet.date) > MAX_AGE
        if first_run or too_old:
            conn.execute(
                """INSERT INTO posts(tweet_id, account, tweet_date, content, tweet_url, status)
                   VALUES(?,?,?,?,?,?)""",
                (str(tweet.id), username, tweet.date.isoformat(),
                 clean_tweet_text(tweet), tweet_url, "seeded"),
            )
            conn.commit()
            continue
        conn.execute(
            """INSERT INTO posts(tweet_id, account, tweet_date, content, tweet_url, status)
               VALUES(?,?,?,?,?,?)""",
            (str(tweet.id), username, tweet.date.isoformat(),
             clean_tweet_text(tweet), tweet_url, "pending"),
        )
        conn.commit()
        await process_tweet(conn, acct, tweet)

    if first_run:
        set_state(conn, seeded_key, "1")
        log(conn, "INFO", username, f"seeded existing timeline ({len(tweets)} tweets scanned)")
    set_state(conn, f"last_check_{username.lower()}",
              datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))


async def retry_failed(api, conn):
    """Retry failed/stuck posts by re-fetching the tweet."""
    rows = conn.execute(
        "SELECT tweet_id, account FROM posts WHERE status IN ('failed','pending') "
        "AND attempts < ?", (MAX_ATTEMPTS,),
    ).fetchall()
    by_user = {a["x_username"].lower(): a for a in CONFIG["accounts"]}
    for row in rows:
        acct = by_user.get(row["account"].lower())
        if not acct:
            continue
        tweet = await api.tweet_details(int(row["tweet_id"]))
        if tweet is None:
            conn.execute(
                "UPDATE posts SET status='skipped', error='tweet deleted' WHERE tweet_id=?",
                (row["tweet_id"],),
            )
            conn.commit()
            continue
        await process_tweet(conn, acct, tweet)


async def update_pool_health(api, conn):
    stats = await api.pool.stats()
    set_state(conn, "pool_active", stats.get("active", 0))
    set_state(conn, "pool_total", stats.get("total", 0))


async def main():
    conn = db()
    api = API(CONFIG["accounts_db"])
    os.makedirs(CONFIG["media_dir"], exist_ok=True)

    # expose npubs for the dashboard (public keys only, never secrets)
    from nostr_sdk import Keys
    for acct in CONFIG["accounts"]:
        npub = Keys.parse(nsec_for(acct)).public_key().to_bech32()
        set_state(conn, f"npub_{acct['x_username'].lower()}", npub)

    log(conn, "INFO", None, "poller started")
    while True:
        for acct in CONFIG["accounts"]:
            key = f"poll_{acct['x_username'].lower()}"
            try:
                await poll_account(api, conn, acct)
                await resolve(conn, key, f"@{acct['x_username']} polling recovered")
            except Exception as e:
                log(conn, "ERROR", acct["x_username"],
                    f"poll failed: {type(e).__name__}: {e}")
                await alert(conn, key,
                            f"X polling failed for @{acct['x_username']}",
                            f"{type(e).__name__}: {e}", priority="high", tags=["warning"])
        try:
            await retry_failed(api, conn)
            await update_pool_health(api, conn)
            active = int(get_state(conn, "pool_active", "0") or "0")
            if active == 0:
                await alert(conn, "x_sessions",
                            "All X sessions are down",
                            "twscrape reports 0 active accounts — the X login cookies have "
                            "likely expired. Cross-posting is paused until they are refreshed.",
                            priority="max", tags=["rotating_light"])
            else:
                await resolve(conn, "x_sessions", "X sessions restored",
                              f"{active} active session(s)")
        except Exception as e:
            log(conn, "ERROR", None, f"maintenance failed: {e}")
        set_state(conn, "last_cycle",
                  datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        await asyncio.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    asyncio.run(main())
