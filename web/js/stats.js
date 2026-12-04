// Visit stats: what this page tells the relay about the visit, over the connection it already holds for the
// transactions (server/visits.py keeps it; server/stats.py reports). No cookies and no tracking script. Sent:
// a random id for this page load (so a reconnect is the same visit), the page, the site a visitor came from, and
// as they change: the sound (off / the transactions / the radio) and whether the tab is in front; plus a few
// events (the Fireworks window opened, a donation sent from it, About opened). Pages dispatch those as
// "bchsonify:stat" events on window. ?me=1 marks this browser as the site owner's (?me=0 unmarks it), so the
// report can leave those visits out.

const ME_KEY = "bchsonify.me";

/** feed: the RelayFeed (its send(), and onopen called on every connect); sound(): "off" | "tx" | "radio". */
export function visitStats(feed, sound) {
  const id = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
  let me = false;
  try {
    const m = /[?&]me=([01])\b/.exec(location.search);
    if (m) m[1] === "1" ? localStorage.setItem(ME_KEY, "1") : localStorage.removeItem(ME_KEY);
    me = localStorage.getItem(ME_KEY) === "1";
  } catch { /* no storage: not marked */ }
  let ref = "";
  try { const r = new URL(document.referrer); if (r.host !== location.host) ref = r.host; } catch { /* none */ }
  const page = location.pathname.split("/").pop() || "index.html";
  const state = () => ({ sound: sound(), front: document.visibilityState === "visible" });
  let last = "";
  feed.onopen = () => { const s = state(); last = JSON.stringify(s); feed.send({ type: "visit", id, page, ref, me, ...s }); };
  const check = () => { const s = state(), k = JSON.stringify(s); if (k !== last) { last = k; feed.send({ type: "state", ...s }); } };
  setInterval(check, 1000);
  document.addEventListener("visibilitychange", check);
  window.addEventListener("bchsonify:stat", (e) => feed.send({ type: "event", name: e.detail }));
}

/** For other modules: report an event (no-op when the page has no stats). */
export const stat = (name) => window.dispatchEvent(new CustomEvent("bchsonify:stat", { detail: name }));
