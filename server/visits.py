"""Visit stats, inside the relay: one line per page connection, appended to a JSON-lines file (--visits).

Every page that shows the scene holds a WebSocket to the relay for as long as it's open, and tells it about the
visit over that same connection (web/js/stats.js): a random id for the page load (a reconnect keeps it), which
page, the site it came from, and, as they change, the sound (off / the transactions / the radio) and whether the
tab is in front. The relay adds up the seconds in each, and writes the visit when the connection closes:

  {"type": "visit", "start": t, "end": t, "visitor": "3f9a…", "device": "phone", "id": "…", "page": "index.html",
   "ref": "example.com", "me": false, "secs": {"tx_front": 312.4, "radio_back": 60.0, …}, "events": {"fireworks": 1}}

"visitor" tells visitors apart within one UTC day and no longer: an HMAC of the day and the IP address under a
secret kept next to the file (never the address itself). "me": the site's owner, who marked their browsers with
?me=1. The relay also writes each donation it sees ({"type": "donation", "t", "txid", "sats"}). server/stats.py
reads the file.
"""
import collections
import hashlib
import hmac
import json
import os
import re
import secrets
import time

SOUNDS = {"off", "tx", "radio"}
EVENTS = {"fireworks", "about", "donated", "radio-tracks"}  # what a page may report (anything else is ignored)
MAX_MESSAGES = 5000  # per connection; past that, it's ignored


def device(ua):
    ua = ua or ""
    if re.search(r"bot|crawl|spider|slurp|curl|wget|python|headless", ua, re.I):
        return "bot"
    if re.search(r"iPad|Tablet", ua):
        return "tablet"
    if re.search(r"Mobi|Android|iPhone", ua):
        return "phone"
    return "desktop"


def text(v, n):
    return v[:n] if isinstance(v, str) else ""


class VisitLog:
    def __init__(self, path):
        self.path = path
        key = os.path.join(os.path.dirname(path) or ".", "visits.secret")
        if not os.path.exists(key):
            fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(32))
        with open(key) as f:
            self.secret = f.read().strip().encode()

    def visitor(self, ip, t):
        day = time.strftime("%Y-%m-%d", time.gmtime(t))
        return hmac.new(self.secret, f"{day}|{ip}".encode(), hashlib.sha256).hexdigest()[:16]

    def write(self, rec):
        try:
            with open(self.path, "a") as f:
                f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        except OSError as e:
            print(f"visits: couldn't write ({e!r})", flush=True)

    def visit(self, headers):
        """A new connection; headers: its HTTP request's (Caddy's X-Forwarded-For holds the visitor's address)."""
        ip = (headers.get("X-Forwarded-For") or "").split(",")[0].strip() or "?"
        return Visit(self, self.visitor(ip, time.time()), device(headers.get("User-Agent")))


class Visit:
    def __init__(self, log, visitor, dev):
        self.log, self.start = log, time.time()
        self.rec = {"type": "visit", "visitor": visitor, "device": dev}
        self.sound, self.front, self.since = "off", True, self.start
        self.secs, self.events, self.n = collections.Counter(), collections.Counter(), 0

    def tick(self, now):
        self.secs[f"{self.sound}_{'front' if self.front else 'back'}"] += now - self.since
        self.since = now

    def message(self, raw):
        self.n += 1
        if self.n > MAX_MESSAGES or not isinstance(raw, str) or len(raw) > 2000:
            return
        try:
            m = json.loads(raw)
        except ValueError:
            return
        if not isinstance(m, dict):
            return
        kind = m.get("type")
        if kind == "visit":
            self.rec.update(id=re.sub(r"[^0-9a-f]", "", text(m.get("id"), 32)), page=text(m.get("page"), 40),
                            ref=text(m.get("ref"), 80), me=m.get("me") is True)
        if kind in ("visit", "state"):
            self.tick(time.time())
            if m.get("sound") in SOUNDS:
                self.sound = m["sound"]
            self.front = m.get("front") is not False
        elif kind == "event" and m.get("name") in EVENTS:
            self.events[m["name"]] += 1

    def close(self):
        now = time.time()
        self.tick(now)
        self.rec.update(start=round(self.start, 1), end=round(now, 1),
                        secs={k: round(v, 1) for k, v in self.secs.items() if v >= 0.05}, events=dict(self.events))
        self.log.write(self.rec)
