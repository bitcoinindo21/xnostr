"""Manually cross-post one tweet by URL or id (used for testing).

Usage: venv/bin/python repost.py <tweet_url_or_id>
"""
import asyncio
import re
import sys

from twscrape import API

from common import CONFIG, clean_tweet_text, db, log
from poller import process_tweet


async def main():
    arg = sys.argv[1]
    m = re.search(r"(\d{15,25})", arg)
    if not m:
        print("could not parse tweet id from:", arg)
        sys.exit(1)
    tweet_id = int(m.group(1))

    api = API(CONFIG["accounts_db"])
    tweet = await api.tweet_details(tweet_id)
    if tweet is None:
        print("tweet not found")
        sys.exit(1)

    username = tweet.user.username
    acct = next(
        (a for a in CONFIG["accounts"] if a["x_username"].lower() == username.lower()),
        None,
    )
    if not acct:
        print(f"tweet is from @{username}, which is not a configured account")
        sys.exit(1)

    conn = db()
    tweet_url = f"https://x.com/{username}/status/{tweet.id}"
    conn.execute(
        """INSERT INTO posts(tweet_id, account, tweet_date, content, tweet_url, status)
           VALUES(?,?,?,?,?, 'pending')
           ON CONFLICT(tweet_id) DO UPDATE SET status='pending', attempts=0, error=NULL""",
        (str(tweet.id), username, tweet.date.isoformat(), clean_tweet_text(tweet), tweet_url),
    )
    conn.commit()
    await process_tweet(conn, acct, tweet)
    row = conn.execute(
        "SELECT status, event_id, relays_ok, relays_total, error FROM posts WHERE tweet_id=?",
        (str(tweet.id),),
    ).fetchone()
    print(dict(row))


if __name__ == "__main__":
    asyncio.run(main())
