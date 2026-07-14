"""Download tweet media, rehost it locally, and publish notes to Nostr."""
import json
import os
import re
from datetime import timedelta

import httpx
from nostr_sdk import Client, EventBuilder, Keys, NostrSigner, RelayUrl, Tag

from common import CONFIG

MEDIA_DIR = CONFIG["media_dir"]
MEDIA_BASE_URL = CONFIG["media_base_url"].rstrip("/")
RELAYS = CONFIG["relays"]

MIME_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
}

DOWNLOAD_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}


def _ext_from_url(url):
    path = url.split("?")[0]
    m = re.search(r"(\.[a-zA-Z0-9]{2,4})$", path)
    return (m.group(1).lower() if m else ".bin")


def collect_media_urls(tweet):
    """Return [(source_url, ext)] for all media on a tweet, best quality."""
    items = []
    media = tweet.media
    if not media:
        return items
    for p in media.photos or []:
        ext = _ext_from_url(p.url)
        items.append((f"{p.url}?name=large", ext))
    for v in media.videos or []:
        mp4s = [x for x in (v.variants or []) if "mp4" in (x.contentType or "")]
        if mp4s:
            best = max(mp4s, key=lambda x: x.bitrate or 0)
            items.append((best.url, ".mp4"))
    for g in media.animated or []:
        if g.videoUrl:
            items.append((g.videoUrl, ".mp4"))
    return items


async def download_and_rehost(tweet):
    """Download all tweet media to the local media dir. Returns list of dicts."""
    sources = collect_media_urls(tweet)
    if not sources:
        return []
    tweet_dir = os.path.join(MEDIA_DIR, str(tweet.id))
    os.makedirs(tweet_dir, exist_ok=True)
    results = []
    async with httpx.AsyncClient(
        headers=DOWNLOAD_HEADERS, timeout=180, follow_redirects=True
    ) as http:
        for idx, (src, ext) in enumerate(sources):
            fname = f"{idx}{ext}"
            fpath = os.path.join(tweet_dir, fname)
            if not (os.path.exists(fpath) and os.path.getsize(fpath) > 0):
                async with http.stream("GET", src) as resp:
                    resp.raise_for_status()
                    tmp = fpath + ".part"
                    with open(tmp, "wb") as f:
                        async for chunk in resp.aiter_bytes(1 << 16):
                            f.write(chunk)
                    os.replace(tmp, fpath)
                os.chmod(fpath, 0o644)
            results.append(
                {
                    "url": f"{MEDIA_BASE_URL}/{tweet.id}/{fname}",
                    "mime": MIME_BY_EXT.get(ext, "application/octet-stream"),
                    "bytes": os.path.getsize(fpath),
                }
            )
    return results


def build_note_content(text, media_items):
    parts = []
    if text:
        parts.append(text)
    if media_items:
        parts.append("\n".join(m["url"] for m in media_items))
    return "\n\n".join(parts).strip()


async def publish_note(nsec, content, media_items, hashtags, tweet_url):
    """Sign and publish a kind-1 note. Returns (event_id_bech32, ok, total)."""
    keys = Keys.parse(nsec)
    client = Client(NostrSigner.keys(keys))
    for r in RELAYS:
        await client.add_relay(RelayUrl.parse(r))
    await client.connect()
    try:
        tags = []
        for m in media_items:
            tags.append(Tag.parse(["imeta", f"url {m['url']}", f"m {m['mime']}"]))
        for h in hashtags or []:
            tags.append(Tag.hashtag(h.lower()))
        if tweet_url:
            tags.append(Tag.parse(["proxy", tweet_url, "web"]))
        builder = EventBuilder.text_note(content).tags(tags)
        output = await client.send_event_builder(builder)
        ok = len(output.success)
        total = ok + len(output.failed)
        event_id = output.id.to_bech32()
        return event_id, ok, total
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


def media_summary(media_items):
    return json.dumps(media_items)
