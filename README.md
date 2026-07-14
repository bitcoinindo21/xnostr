<p align="center">
  <img src="assets/banner.svg" alt="xnostr — mirror your X posts to Nostr" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-a56cf5" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/self--hosted-yes-3fb950" alt="Self-hosted">
  <img src="https://img.shields.io/badge/X%20API%20fees-%240-f7931a" alt="No API fees">
</p>

**xnostr** automatically mirrors everything you post on X to your Nostr
identities. Post on X like you always do — seconds later the same note, with
the same pictures and videos, is live on Nostr under your own keys.

It's a single small service you run on your own server. No paid X API, no
third-party bridge holding your keys, no rented infrastructure.

Goal: Spread uncensorable Bitcoin edcuation all over the world!

<p align="center">
  <img src="assets/dashboard.png" alt="xnostr dashboard" width="90%">
</p>

## Features

- 🔁 **Full mirroring** — text, single photos, multi-photo posts, videos and
  GIFs. Media is downloaded in original quality and **rehosted on your own
  domain**, so your Nostr posts never depend on X's servers.
- 👥 **Any number of account pairs** — map each X account to its own Nostr
  key. One service handles them all.
- 🆓 **No paid API** — reads your timelines using your own X login session
  (exported browser cookies). One valid session is enough to read all your
  public accounts.
- 🎛 **Dashboard** — post log with links to X and Nostr, per-account health,
  relay acceptance stats, system log. Password-protected, read-only by design.
- 📌 **Manual repost** — paste any x.com URL, pick a Nostr account, click
  publish. Great for older posts or one-offs.
- 🔔 **Alerts via [ntfy.sh](https://ntfy.sh)** — get a push notification on
  your phone if sessions expire or publishing breaks, and a recovery message
  when it's fixed. Edge-triggered with cooldown: one alert per problem, not a
  flood.
- 🧹 **Sane filtering** — mirrors your original posts only; skips retweets,
  replies and quote tweets. Existing tweets are marked as seen on first run,
  so deploying never spams your Nostr profile.
- 🔐 **Security first** — keys live in one `chmod 600` file owned by a
  dedicated system user; the dashboard process never reads them; systemd
  hardening (`ProtectSystem=strict`, `NoNewPrivileges`) contains the blast
  radius.
- ♻️ **Self-healing** — failed posts retry automatically; services restart on
  crash and reboot; deleted tweets are detected and skipped.

## How it works

```mermaid
flowchart LR
    X[("𝕏 timelines")] -->|"poll every 5 min\n(your session cookies)"| P[poller]
    P -->|"download media"| M[("media/\nyour domain")]
    P -->|"sign with your nsec\n+ publish"| R[("Nostr relays")]
    P --> DB[(SQLite)]
    D[dashboard] --> DB
    D -->|"manual repost"| P2[publisher]
    P -->|"alerts"| N[["ntfy.sh → your phone"]]
```

Every few minutes the poller fetches each account's timeline. New original
posts get their media downloaded and rehosted, t.co links expanded, hashtags
converted to Nostr `t` tags, and a kind-1 note (with NIP-92 `imeta` media tags
and a NIP-48 `proxy` tag pointing at the original) is signed with that
account's key and published to your relays.

## Requirements

- A Linux server (tested on Ubuntu 22.04/24.04) with a domain pointed at it
- Python 3.10+
- nginx (or any reverse proxy) + HTTPS for the dashboard and media hosting
- Your Nostr private keys (`nsec…`) and X accounts you own

## Quick start

```bash
git clone https://github.com/YOURNAME/xnostr.git
cd xnostr
sudo bash install.sh
```

The installer sets up `/opt/xnostr` with a venv, a dedicated `xnostr` system
user, and two systemd services. Then:

**1. Configure** — edit `/opt/xnostr/config.json`:

```jsonc
{
  "media_base_url": "https://bridge.example.com/media",
  "relays": ["wss://relay.damus.io", "wss://nos.lol", "wss://relay.primal.net"],
  "accounts": [
    {"x_username": "myaccount",  "nsec_env": "NSEC_MYACCOUNT"}
  ],
  "ntfy": {"enabled": true, "topic": "pick-a-long-random-secret"}
}
```

**2. Add your keys** — edit `/opt/xnostr/.env`:

```bash
NSEC_MYACCOUNT=nsec1...
```

**3. Import X sessions** — export a `cookies.txt` for x.com from your browser
(guide: [docs/cookies.md](docs/cookies.md)), drop it in
`/opt/xnostr/cookies/myaccount.txt`, then:

```bash
sudo -u xnostr /opt/xnostr/venv/bin/python /opt/xnostr/import_cookies.py
```

**4. Wire up nginx** — copy [nginx/xnostr.conf.example](nginx/xnostr.conf.example)
to `/etc/nginx/sites-available/`, set your domain, enable it, and run
`certbot --nginx` for HTTPS. The dashboard listens on `127.0.0.1:8080`; the
`/media/` location serves rehosted files publicly (Nostr clients need that).

**5. Start it:**

```bash
sudo systemctl start xnostr-poller xnostr-dashboard
```

Open your domain, log in with the dashboard password the installer printed
(it's in `/opt/xnostr/.env.dash`), and post something on X. Within one poll
interval it appears on Nostr — and in the post log.

## Alerts on your phone

xnostr pushes alerts through [ntfy.sh](https://ntfy.sh) — free, no account
needed. Set a long random `topic` in `config.json` (treat it like a password),
install the ntfy app, subscribe to your topic, and hit **Send test
notification** on the dashboard.

You'll be notified when: all X sessions have expired (posting is paused),
a post permanently failed after retries — and when things recover.

## FAQ

**Why session cookies instead of the official API?**
X's cheapest read-capable API tier is $200/month. Your own browser session
reads your own public posts for free. The trade-off: it's unofficial, and
sessions eventually expire (typically after months) — xnostr alerts you and a
refresh takes two minutes. Use at your own judgement; it only ever *reads*
your own timelines.

**Does it post my retweets and replies?**
No — original posts only. Quote tweets are skipped too. This keeps your Nostr
profile clean. (Threads: the first tweet is mirrored; self-replies are not.)

**What happens when I install it — will it spam my old tweets?**
No. On first run every existing tweet is marked as seen. Only tweets posted
*after* deployment are mirrored. Want an old post on Nostr? Use the manual
repost box.

**Where do images/videos live?**
On your server, served by nginx from `/opt/xnostr/media/` at your own domain,
in the highest quality X provides. Your posts survive even if the X originals
are deleted.

**Can one X account post to multiple Nostr identities, or vice versa?**
The automation is 1:1 per config entry, but the manual repost box lets you
publish any tweet to any configured Nostr account.

**How do I check it's healthy?**
The dashboard shows last-check times, session count, relay acceptance per
post, and a live log. Or `journalctl -u xnostr-poller -f` on the server.

## Project layout

| File | Purpose |
|---|---|
| `poller.py` | main loop: fetch timelines, filter, trigger publishing |
| `publisher.py` | media download/rehost + Nostr signing & publishing |
| `manual.py` | manual repost logic (dashboard button) |
| `dashboard.py` | FastAPI app: dashboard + JSON API (read-only, basic auth) |
| `dashboard.html` | the dashboard UI (no build step, single file) |
| `notifier.py` | ntfy.sh alerts with edge-triggering and cooldown |
| `import_cookies.py` | register exported X cookies with the scraper |
| `repost.py` | CLI repost tool (`repost.py <tweet-url>`) |
| `install.sh` | one-shot installer for Debian/Ubuntu |

## Security notes

- Your `nsec` keys are read by exactly one process (the poller/publisher) from
  a root-inaccessible-to-web, `chmod 600` file. They never appear in the
  dashboard, API responses, or logs.
- The dashboard is read-only except for the manual repost action, and
  everything sits behind HTTP basic auth — put it behind HTTPS (certbot).
- Your X cookies grant full account access — `cookies/` is mode `700`. Never
  commit `.env`, `config.json` or `cookies/` (the repo's `.gitignore` already
  excludes them).

## Disclaimer

Reading X through your own account session is not an official API and may
conflict with X's terms of service. You use this software with your own
accounts, at your own risk. Not affiliated with X Corp or the Nostr project.

## License

[MIT](LICENSE) — do whatever you want, keep the notice.
