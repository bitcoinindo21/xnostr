"""ntfy.sh notifications with edge-triggered alerting and cooldown.

An alert fires once when a subsystem breaks, stays quiet while it is still
broken (re-notifying only every RENOTIFY_SECONDS), and sends a recovery
message when it comes back. This prevents a flood of identical alerts.
"""
import time

import httpx

from common import CONFIG, get_state, log, set_state

NTFY = CONFIG.get("ntfy", {})
RENOTIFY_SECONDS = 6 * 3600  # while still broken, remind at most every 6h


async def notify(title, message, priority="default", tags=None):
    """Low-level push to the ntfy topic. Returns True if delivered."""
    if not NTFY.get("enabled") or not NTFY.get("topic"):
        return False
    server = NTFY.get("server", "https://ntfy.sh").rstrip("/")
    url = f"{server}/{NTFY['topic']}"
    # HTTP headers must be latin-1; strip any emoji/unicode from the title.
    safe_title = title.encode("ascii", "ignore").decode().strip() or "Bridge alert"
    headers = {"Title": safe_title, "Priority": str(priority)}
    if tags:
        headers["Tags"] = ",".join(tags)
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            r = await http.post(url, content=message.encode("utf-8"), headers=headers)
            return r.status_code < 300
    except Exception:
        return False


async def alert(conn, key, title, message, priority="high", tags=None):
    """Fire an alert unless we are already alerting on this key (with cooldown)."""
    now = int(time.time())
    state = get_state(conn, f"alert_{key}")
    last = int(get_state(conn, f"alert_ts_{key}", "0") or "0")
    if state != "alerting" or (now - last) > RENOTIFY_SECONDS:
        await notify(title, message, priority=priority, tags=tags or ["warning"])
        set_state(conn, f"alert_{key}", "alerting")
        set_state(conn, f"alert_ts_{key}", now)
        log(conn, "ERROR", None, f"ALERT [{key}] {title}: {message}")


async def resolve(conn, key, title, message="recovered"):
    """Clear an alert and send a recovery note, only if it was alerting."""
    if get_state(conn, f"alert_{key}") == "alerting":
        await notify(title, message, priority="default", tags=["white_check_mark"])
        set_state(conn, f"alert_{key}", "ok")
        log(conn, "INFO", None, f"RESOLVED [{key}] {title}")
