"""Read-only dashboard for the X -> Nostr bridge. Never touches secret keys."""
import json
import os
import re
import secrets

from dotenv import dotenv_values
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel
from twscrape import API

from common import CONFIG, db, get_state
from manual import publish_manual
from notifier import notify

BASE = os.path.dirname(os.path.abspath(__file__))
DASH_ENV = dotenv_values(os.path.join(BASE, ".env.dash"))
DASH_USER = DASH_ENV.get("DASH_USER", "admin")
DASH_PASS = DASH_ENV.get("DASH_PASS", "")
NSEC_ENV = dotenv_values(os.path.join(BASE, ".env"))

app = FastAPI(title="X to Nostr Bridge", docs_url=None, redoc_url=None)
security = HTTPBasic()


def ntfy_info():
    n = CONFIG.get("ntfy", {})
    server = n.get("server", "https://ntfy.sh").rstrip("/")
    topic = n.get("topic")
    return {
        "enabled": bool(n.get("enabled") and topic),
        "topic": topic,
        "subscribe_url": f"{server}/{topic}" if topic else None,
    }


class RepostReq(BaseModel):
    url: str
    account: str


def auth(credentials: HTTPBasicCredentials = Depends(security)):
    user_ok = secrets.compare_digest(credentials.username.encode(), DASH_USER.encode())
    pass_ok = secrets.compare_digest(credentials.password.encode(), DASH_PASS.encode())
    if not (user_ok and pass_ok and DASH_PASS):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


@app.get("/api/summary")
def summary(_: str = Depends(auth)):
    conn = db()
    accounts = []
    for acct in CONFIG["accounts"]:
        u = acct["x_username"]
        lu = u.lower()
        counts = dict(
            conn.execute(
                "SELECT status, COUNT(*) c FROM posts WHERE lower(account)=? GROUP BY status",
                (lu,),
            ).fetchall()
        )
        last_post = conn.execute(
            "SELECT posted_at FROM posts WHERE lower(account)=? AND status='posted' "
            "ORDER BY posted_at DESC LIMIT 1",
            (lu,),
        ).fetchone()
        accounts.append(
            {
                "x_username": u,
                "npub": get_state(conn, f"npub_{lu}"),
                "last_check": get_state(conn, f"last_check_{lu}"),
                "last_post": last_post["posted_at"] if last_post else None,
                "posted": counts.get("posted", 0),
                "failed": counts.get("failed", 0),
                "seeded": counts.get("seeded", 0),
                "skipped": counts.get("skipped", 0),
            }
        )
    result = {
        "accounts": accounts,
        "last_cycle": get_state(conn, "last_cycle"),
        "pool_active": get_state(conn, "pool_active"),
        "pool_total": get_state(conn, "pool_total"),
        "relays": CONFIG["relays"],
        "poll_interval": CONFIG["poll_interval_seconds"],
        "ntfy": ntfy_info(),
    }
    conn.close()
    return JSONResponse(result)


@app.post("/api/repost")
async def repost(req: RepostReq, _: str = Depends(auth)):
    m = re.search(r"(\d{15,25})", req.url or "")
    if not m:
        raise HTTPException(400, "Couldn't find a tweet ID in that URL.")
    acct = next(
        (a for a in CONFIG["accounts"] if a["x_username"].lower() == req.account.lower()),
        None,
    )
    if not acct:
        raise HTTPException(400, "Unknown target account.")
    nsec = NSEC_ENV.get(acct["nsec_env"])
    if not nsec:
        raise HTTPException(500, "Signing key not available for that account.")
    api = API(CONFIG["accounts_db"])
    try:
        tweet = await api.tweet_details(int(m.group(1)))
    except Exception as e:
        raise HTTPException(502, f"Could not fetch the tweet: {e}")
    if tweet is None:
        raise HTTPException(404, "Tweet not found, deleted, or not accessible.")
    conn = db()
    try:
        result = await publish_manual(conn, tweet, acct, nsec)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, str(e))
    finally:
        conn.close()
    return JSONResponse(result)


@app.post("/api/test-notification")
async def test_notification(_: str = Depends(auth)):
    info = ntfy_info()
    if not info["enabled"]:
        raise HTTPException(400, "Notifications are not configured.")
    sent = await notify(
        "Test alert",
        "Your X → Nostr bridge notifications are working. You'll get a message here "
        "if the automation ever breaks.",
        priority="default",
        tags=["tada"],
    )
    if not sent:
        raise HTTPException(502, "ntfy did not accept the message.")
    return JSONResponse({"sent": True, "topic": info["topic"]})


@app.get("/api/posts")
def posts(limit: int = 100, _: str = Depends(auth)):
    conn = db()
    rows = conn.execute(
        "SELECT tweet_id, account, tweet_date, content, media_json, tweet_url, "
        "event_id, relays_ok, relays_total, status, attempts, error, source, posted_at "
        "FROM posts WHERE status != 'seeded' ORDER BY tweet_date DESC LIMIT ?",
        (min(limit, 500),),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["media"] = json.loads(d.pop("media_json") or "[]")
        out.append(d)
    conn.close()
    return JSONResponse(out)


@app.get("/api/logs")
def logs(limit: int = 100, _: str = Depends(auth)):
    conn = db()
    rows = conn.execute(
        "SELECT ts, level, account, message FROM logs ORDER BY id DESC LIMIT ?",
        (min(limit, 500),),
    ).fetchall()
    out = [dict(r) for r in rows]
    conn.close()
    return JSONResponse(out)


@app.get("/", response_class=HTMLResponse)
def index(_: str = Depends(auth)):
    with open(os.path.join(BASE, "dashboard.html")) as f:
        return f.read()
