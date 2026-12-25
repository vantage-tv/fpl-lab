"""Polite reader for the FPL Lab relay (or FPL itself): batches of 16, one batch every `gap` seconds, stops when errors rise.
Names are dropped before anything is kept or written to disk."""
import json, time, urllib.request, urllib.parse, urllib.error, sys, os
R = "https://api.fpllab.co.uk"
# "name" stays because chips have one: entry pages (which carry the team name) are never read here
DROP = {"player_name", "entry_name", "player_first_name", "player_last_name", "club_badge_src", "leagues", "kit"}
def scrub(x):
    if isinstance(x, dict): return {k: scrub(v) for k, v in x.items() if k not in DROP}
    if isinstance(x, list): return [scrub(v) for v in x]
    return x
class Relay:
    def __init__(s, gap=2.0, max_bad=5):
        s.gap, s.last, s.bad, s.max_bad, s.reqs, s.items, s.log = gap, 0, 0, max_bad, 0, 0, []
    def batch(s, paths):
        time.sleep(max(0, s.last + s.gap - time.time())); s.last = time.time()
        q = "&".join("p=" + urllib.parse.quote(p, safe="") for p in paths)
        req = urllib.request.Request(f"{R}/batch?{q}", headers={"Origin": "https://fpllab.co.uk", "User-Agent": "fpl-lab-research"})
        t = time.time(); s.reqs += 1; s.items += len(paths)
        try:
            with urllib.request.urlopen(req, timeout=40) as r: d = scrub(json.loads(r.read()))
        except urllib.error.HTTPError as e:
            s.bad += 1; print("HTTP", e.code, file=sys.stderr)
            if s.bad >= s.max_bad: raise SystemExit("too many errors: stopping")
            time.sleep(65 if e.code == 429 else 10); return {}
        except Exception as e:
            s.bad += 1; print("fail", e, file=sys.stderr)
            if s.bad >= s.max_bad: raise SystemExit("too many errors: stopping")
            time.sleep(10); return {}
        err = [v["error"] for v in d.values() if isinstance(v, dict) and "error" in v and v["error"] != 404]
        s.log.append((round(time.time() - t, 2), len(err)))
        if len(err) > 4:
            s.bad += 1; print("item errors", err[:4], file=sys.stderr); time.sleep(20)
            if s.bad >= s.max_bad: raise SystemExit("too many item errors: stopping")
        elif not err: s.bad = max(0, s.bad - 1)
        return d
