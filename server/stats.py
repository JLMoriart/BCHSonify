#!/usr/bin/env python3
"""Visit stats for the site, per UTC day: from the relay's visit log (visits.py) and Caddy's access log.

  python3 stats.py [--days 14] [--me] [--visits FILE] [--access FILE]

Visits are page loads that connected to the relay (a reconnect is the same visit). Listening is time with sound
playing: the transactions' sound ("tx") or BCH Radio, each split into the tab in front and in the background.
The owner's own visits (browsers marked with ?me=1) are left out unless --me. Page loads and where visitors came
from also come from Caddy's log (which sees loads that never connected, e.g. a visitor who left at once).
"""
import argparse
import collections
import json
import os
import statistics
import time

BOT_WORDS = ("bot", "crawl", "spider", "slurp", "curl", "wget", "python", "headless")


def day(t):
    return time.strftime("%Y-%m-%d", time.gmtime(t))


def mins(s):
    return f"{s / 60:.0f}" if s >= 60 or s == 0 else f"{s / 60:.1f}"


def read_jsonl(path):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                pass


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--days", type=int, default=14, help="how many days back (default 14)")
    p.add_argument("--me", action="store_true", help="include the owner's own visits")
    p.add_argument("--visits", default="/var/lib/bchsonify/visits.jsonl")
    p.add_argument("--access", default="/var/log/caddy/access.log")
    a = p.parse_args()
    since = time.time() - a.days * 86400

    # ---- visits: one record per connection; a page load's reconnects merged by its id
    visits, donations, unlabelled, mine = {}, {}, 0, 0
    for r in read_jsonl(a.visits):
        if r.get("type") == "donation" and r.get("t", 0) >= since:
            donations.setdefault(r["txid"], r)
        if r.get("type") != "visit" or r.get("end", 0) < since or r.get("device") == "bot":
            continue
        if not r.get("id"):
            unlabelled += 1
            continue
        v = visits.get(r["id"])
        if v is None:
            visits[r["id"]] = dict(r, secs=collections.Counter(r.get("secs", {})), events=collections.Counter(r.get("events", {})))
        else:
            v["start"], v["end"] = min(v["start"], r["start"]), max(v["end"], r["end"])
            v["secs"].update(r.get("secs", {}))
            v["events"].update(r.get("events", {}))
    if not a.me:
        mine = sum(1 for v in visits.values() if v.get("me"))
        visits = {k: v for k, v in visits.items() if not v.get("me")}

    by_day = collections.defaultdict(list)
    for v in visits.values():
        by_day[day(v["start"])].append(v)
    print(f"Visits, last {a.days} days (UTC){'' if a.me else f'; your own left out: {mine}'}")
    print(f"{'day':10} {'visits':>6} {'people':>6} {'phone':>5} {'sound':>5} {'tx min':>11} {'radio min':>11} "
          f"{'median':>6} {'radio':>5} {'fw':>3} {'don':>3}")
    print(f"{'':10} {'':>6} {'':>6} {'':>5} {'on':>5} {'front/back':>11} {'front/back':>11} {'listen':>6} {'tried':>5}")
    tot = collections.Counter()
    for d in sorted(by_day):
        vs = by_day[d]
        s = collections.Counter()
        for v in vs:
            s.update(v["secs"])
        listened = [v["secs"]["tx_front"] + v["secs"]["tx_back"] + v["secs"]["radio_front"] + v["secs"]["radio_back"] for v in vs]
        heard = [x for x in listened if x >= 1]
        row = dict(visits=len(vs), people=len({v["visitor"] for v in vs}), phone=sum(v["device"] in ("phone", "tablet") for v in vs),
                   sound=len(heard), radio=sum(1 for v in vs if v["secs"]["radio_front"] + v["secs"]["radio_back"] >= 1),
                   fw=sum(v["events"]["fireworks"] for v in vs), don=sum(v["events"]["donated"] for v in vs))
        tot.update(row)
        tot.update({k: s[k] for k in ("tx_front", "tx_back", "radio_front", "radio_back")})
        print(f"{d:10} {row['visits']:6} {row['people']:6} {row['phone']:5} {row['sound']:5} "
              f"{mins(s['tx_front']) + '/' + mins(s['tx_back']):>11} {mins(s['radio_front']) + '/' + mins(s['radio_back']):>11} "
              f"{mins(statistics.median(heard)) if heard else '-':>6} {row['radio']:5} {row['fw']:3} {row['don']:3}")
    if by_day:
        print(f"{'total':10} {tot['visits']:6} {'':>6} {tot['phone']:5} {tot['sound']:5} "
              f"{mins(tot['tx_front']) + '/' + mins(tot['tx_back']):>11} {mins(tot['radio_front']) + '/' + mins(tot['radio_back']):>11}")
    else:
        print("(none yet)")
    print("people: told apart within a day only. sound on: visits that heard at least a second. median listen: minutes,")
    print("of the visits that listened. fw: Fireworks window opened. don: donations sent from it with a connected wallet.")
    if unlabelled:
        print(f"({unlabelled} connections that never said which page: an old cached page, or not the site)")

    pages, refs, events = collections.Counter(), collections.Counter(), collections.Counter()
    for v in visits.values():
        pages[v.get("page") or "?"] += 1
        if v.get("ref"):
            refs[v["ref"]] += 1
        events.update(v["events"])
    if pages:
        print("\nPages:", ", ".join(f"{k} {n}" for k, n in pages.most_common()))
        print("Events:", ", ".join(f"{k} {n}" for k, n in events.most_common()) or "none")
        print("Came from:", ", ".join(f"{k} {n}" for k, n in refs.most_common(15)) or "nowhere recorded (typed, bookmarked, or apps that hide it)")

    print(f"\nDonations seen by the relay: {len(donations)}, "
          f"{sum(r['sats'] for r in donations.values()) / 1e8:.8f} BCH")
    for r in sorted(donations.values(), key=lambda r: r["t"]):
        print(f"  {time.strftime('%Y-%m-%d %H:%M', time.gmtime(r['t']))}  {r['sats'] / 1e8:.8f} BCH  {r['txid'][:16]}")

    # ---- Caddy: page loads (the visitors' pages, not files or the feed), where they came from
    loads, lrefs = collections.Counter(), collections.Counter()
    for r in read_jsonl(a.access):
        if r.get("ts", 0) < since or r.get("logger") != "http.log.access" and not r.get("request"):
            continue
        q, st = r.get("request", {}), r.get("status")
        uri = (q.get("uri") or "").split("?")[0]
        if q.get("method") != "GET" or st not in (200, 304) or uri not in ("/", "/index.html", "/music.html", "/studio.html"):
            continue
        h = q.get("headers", {})
        ua = " ".join(h.get("User-Agent", [])).lower()
        if any(w in ua for w in BOT_WORDS):
            continue
        loads[(day(r["ts"]), uri)] += 1
        ref = " ".join(h.get("Referer", []))
        host = ref.split("/")[2] if ref.count("/") >= 2 else ""
        if host and host != q.get("host"):
            lrefs[host] += 1
    if loads:
        print("\nPage loads (Caddy, bots left out; includes yours):")
        for d in sorted({d for d, _ in loads}):
            print(f"  {d}  " + ", ".join(f"{u} {loads[(d, u)]}" for u in ("/", "/index.html", "/music.html", "/studio.html") if loads[(d, u)]))
        print("  came from:", ", ".join(f"{k} {n}" for k, n in lrefs.most_common(15)) or "nowhere recorded")


if __name__ == "__main__":
    main()
