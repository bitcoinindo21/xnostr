"""Register X login sessions with the scraper from exported cookie files.

Put one Netscape-format cookies.txt per X account into the cookies/ directory
(see docs/cookies.md for how to export them from your browser), named after
the X username, e.g.:

    cookies/myaccount.txt

Then run:

    venv/bin/python import_cookies.py

Re-run it any time you refresh a cookie file; existing accounts are updated.
"""
import asyncio
import glob
import os
import sys

from twscrape import API

from common import BASE, CONFIG

COOKIES_DIR = os.path.join(BASE, "cookies")
KEEP = ["auth_token", "ct0", "kdt", "twid", "guest_id"]


def netscape_to_cookie_str(path):
    pairs = {}
    with open(path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 7:
                pairs[parts[5]] = parts[6]
    if "auth_token" not in pairs or "ct0" not in pairs:
        return None
    return "; ".join(f"{k}={pairs[k]}" for k in KEEP if k in pairs)


async def main():
    files = sorted(glob.glob(os.path.join(COOKIES_DIR, "*.txt")))
    if not files:
        print(f"No cookie files found in {COOKIES_DIR}/")
        print("Export cookies.txt for x.com from your browser and save it there,")
        print("named <x_username>.txt — see docs/cookies.md")
        sys.exit(1)

    api = API(CONFIG["accounts_db"])
    ok = 0
    for path in files:
        username = os.path.splitext(os.path.basename(path))[0]
        cookie_str = netscape_to_cookie_str(path)
        if not cookie_str:
            print(f"✗ {username}: no auth_token/ct0 in {path} — export while logged in")
            continue
        try:
            await api.pool.delete_accounts(username)
        except Exception:
            pass
        try:
            await api.pool.add_account(
                username, "cookie-login", f"{username}@cookie.local", "cookie-login",
                cookies=cookie_str,
            )
            print(f"✓ {username}: session imported")
            ok += 1
        except Exception as e:
            print(f"✗ {username}: {e}")

    stats = await api.pool.stats()
    print(f"\nSessions in pool: {stats.get('active', 0)} active / {stats.get('total', 0)} total")
    if ok:
        print("Tip: verify with a fetch —")
        print(f'  venv/bin/python -c "import asyncio; from twscrape import API; '
              f"api=API('{CONFIG['accounts_db']}'); "
              f'print(asyncio.run(api.user_by_login(\'jack\')))"')


if __name__ == "__main__":
    asyncio.run(main())
