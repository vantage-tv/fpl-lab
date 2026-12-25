"""The sample behind the live overall rank: site/ranksample.json, made once a gameweek, after the deadline.

About 200 pages of FPL's overall league give the points total at every rank before the gameweek (the "curve"). About 2,000
managers, drawn by their rank before the gameweek, give the teams people near each rank picked. The app scores those teams
during the matches and works out everyone's rank from them (method and tests: research/live-rank/README.md).

The file holds no manager IDs or names, and neither does the log. It isn't kept in git. Run by update.yml, and by live.yml when
it's missing. Any problem means no new file, never a failed run.
    python engine/rank_sample.py --out site/ranksample.json --site https://fpllab.co.uk/

It must also be right when it runs late, with matches on. FPL's totals and ranks may then be moving, and before the first
match its table may still be last week's, so which column holds "before the gameweek" isn't assumed: some managers' own
histories (last gameweek's row, which no longer changes) decide it, and check the result again at the end.
"""
import argparse
import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

FPL = "https://fantasy.premierleague.com/api/"
PAGE = "leagues-classic/314/standings/?page_standings={}"
PER_PAGE = 50
SURE = 99_999             # pages known to work; whether FPL serves deeper ones is tried each time
GAP = 0.2                 # seconds between requests: five a second
AT_ONCE = 4
MINUTES = 9               # overall limit
MANAGERS = 2000
EVERY_PAGE = 20           # pages read one by one at the top; below that they thin out evenly by rank
STRIPS = 185
DEEP = 0.9                # pages down to this share of all managers reach the bottom (the last strip, about 5%, is read at one random page)
FEWEST = 700              # teams: fewer than this isn't worth publishing
CHIPS = {"wildcard": "w", "freehit": "f", "bboost": "b", "3xc": "t"}
# Share of the sample by rank before the gameweek; within a band, even steps of log rank (tested in research/live-rank)
BANDS = [(1, 1e3, .15), (1e3, 1e4, .22), (1e4, 1e5, .25), (1e5, 1e6, .20), (1e6, 5e6, .12), (5e6, 5e7, .06)]


class Stop(Exception):
    """No sample this time; the message goes in the log, so it never names a manager or an address."""


class Reader:
    """FPL, politely: a steady pace over all threads, everyone waits when FPL is struggling, and it gives up after too many errors."""
    def __init__(self, get, minutes=MINUTES, gap=GAP, clock=time.monotonic, sleep=time.sleep):
        self.get, self.gap, self.clock, self.sleep = get, gap, clock, sleep
        self.end, self.next, self.lock = clock() + minutes * 60, 0.0, threading.Lock()
        self.reads = self.errors = self.row = 0

    def left(self):
        return self.end - self.clock()

    def __call__(self, path, tries=3, soft=False):
        """The page, or None when FPL doesn't have it (404) or time is up. soft: a refusal is an answer, not FPL struggling."""
        for _ in range(tries):
            with self.lock:
                if self.errors >= 60 or self.row >= 8:
                    raise Stop(f"FPL gave too many errors ({self.errors} in {self.reads} requests)")
                at = max(self.clock(), self.next)
                self.next = at + self.gap
            if at >= self.end:
                return None
            self.sleep(max(0, at - self.clock()))
            try:
                code, body = self.get(FPL + path)
            except Exception:                                      # noqa: BLE001  no answer: its text would hold the address
                code, body = 0, None
            with self.lock:
                self.reads += 1
                if code == 404 or (code == 200 and isinstance(body, dict)):
                    self.row = 0
                    return body if code == 200 else None
                if soft:
                    return None
                self.errors += 1
                self.row += 1
                self.next = max(self.next, self.clock() + min(30, 2 ** self.row))
        return None

    def many(self, fn, items):
        with ThreadPoolExecutor(AT_ONCE) as ex:
            return list(ex.map(fn, items))


def http():
    import requests
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (FPL Lab)"

    def get(url):
        r = s.get(url, timeout=15)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None
    return get


# ---------- choosing ----------
def plan_pages(last, rnd):
    """[(page, how many pages it stands for)]: the first pages all, then one from each of ~185 strips of equal width in log rank."""
    top = min(EVERY_PAGE, last)
    out = [(p, 1) for p in range(1, top + 1)]
    edges = np.unique(np.round(np.geomspace(top + 1, last + 1, STRIPS + 1)).astype(int)) if last > top else []
    return out + [(rnd.randrange(int(a), int(b)), int(b - a)) for a, b in zip(edges[:-1], edges[1:])]


def chance(rank, n, everyone):
    """Chance that a manager with this rank before the gameweek is in a sample of n."""
    for a, b, share in BANDS:
        b = min(b, everyone + 1)
        if a <= rank < b:
            return min(1.0, share * n / rank / np.log(b / a))
    return 0.0


# ---------- the points total at every rank, before the gameweek ----------
def before_rows(rows, rank_col, live_total):
    """rows: [rank, last_rank, total, event_total]. Returns rank and total before the gameweek. FPL's gameweek score doesn't take
    hits off but its total does, so total - score is short by the hits: the totals of the managers ranked beside him show by how much."""
    a = np.asarray(rows, dtype=float)
    r0, s0 = a[:, rank_col], a[:, 2] - (a[:, 3] if live_total else 0)
    o = np.argsort(r0, kind="stable")
    r0, s0 = r0[o], s0[o]
    near = np.array([np.median(s0[max(0, i - 7):i + 8]) for i in range(len(s0))])
    hit = np.where(near - s0 < 2.5, 0, np.round((near - s0) / 4) * 4)
    back = np.empty(len(o), dtype=int)
    back[o] = np.arange(len(o))
    return r0[back], (s0 + hit)[back]


def make_curve(rank, total, everyone):
    """[[total, managers with more points, plus 1], ...], highest first. A tie is a band of ranks (FPL orders it by transfers), so the
    average rank on a total is the middle of its band and the band's top edge is halfway to the total above."""
    ok = rank > 0
    k, inv = np.unique(np.round(total[ok]).astype(int), return_inverse=True)
    y = np.bincount(inv, weights=np.log10(rank[ok])) / np.bincount(inv)
    y = np.minimum.accumulate(y)                                   # more points never means a worse rank
    xs, ys = np.append(k, k[-1] + 1), np.append(y, 0.0)
    if k[0] > 0:
        xs, ys = np.insert(xs, 0, 0), np.insert(ys, 0, max(np.log10(everyone), y[0]))
    out, last = [], None
    for t in range(int(k[-1]), int(xs[0]) - 1, -1):
        r = min(everyone, max(1, round(10 ** float(np.interp(t + 0.5, xs, ys)))))
        if r != last:
            out.append([t, r])
            last = r
    out[-1][1] = everyone                                          # the last row is every manager
    return out


def rank_at(curve, totals):
    """The middle of the band for each total, for checking."""
    c = np.asarray(curve[::-1], dtype=float)
    return 10 ** np.interp(np.asarray(totals, dtype=float) - 0.5, c[:, 0], np.log10(c[:, 1]))


# ---------- one manager ----------
def deadline_picks(reply):
    """[captain, vice, the 15 in line-up order] as they were at the deadline: at the end of a gameweek FPL swaps its auto-subs into the
    line-up, so undo that. None if it isn't a normal team."""
    picks = sorted(reply.get("picks") or [], key=lambda x: x["position"])
    p = [int(x["element"]) for x in picks]
    if len(set(p)) != 15:
        return None
    for s in reversed(reply.get("automatic_subs") or []):
        a, b = p.index(s["element_out"]), p.index(s["element_in"])
        p[a], p[b] = p[b], p[a]
    cap = next((int(x["element"]) for x in picks if x["is_captain"]), None)
    vice = next((int(x["element"]) for x in picks if x["is_vice_captain"]), 0)
    return None if cap is None else [cap, vice, p]


def last_week(history, gw):
    """(rank, total) after the gameweek before, from a manager's history. That row no longer moves."""
    r = next((x for x in (history or {}).get("current") or [] if x["event"] == gw - 1), None)
    return (r["overall_rank"], r["total_points"]) if r and r.get("overall_rank") else None


def columns(rows, truth):
    """Which columns of the table hold "before the gameweek", decided by managers' own histories.
    rows: [rank, last_rank, total, event_total]; truth: [(rank, total)]. Returns (rank column, total includes this gameweek)."""
    def rank_ok(col):
        return np.mean([abs(r[col] / t[0] - 1) < .01 for r, t in zip(rows, truth)])

    def total_ok(live):                                            # short by whole hits is fine: before_rows puts them back
        gaps = [t[1] - (r[2] - (r[3] if live else 0)) for r, t in zip(rows, truth)]
        return np.mean([g == 0 or (0 < g <= 40 and g % 4 == 0) for g in gaps])
    rk, tot = max((1, 0), key=rank_ok), max((True, False), key=total_ok)      # on a tie, the reading that stays right during matches
    if len(truth) < 10 or rank_ok(rk) < .8 or total_ok(tot) < .8:
        raise Stop(f"FPL's table couldn't be matched to last gameweek's ranks ({len(truth)} checked, ranks {rank_ok(rk):.0%}, totals {total_ok(tot):.0%})")
    return rk, tot


# ---------- all together ----------
def build(read, gw, everyone, seed=None):
    rnd = random.Random(seed)
    # 1. the overall league: [manager, pages it stands for, rank, last_rank, total, event_total]
    def page(x):
        d = read(PAGE.format(x[0]), soft=x[0] > SURE)
        s = (d or {}).get("standings") or {}
        if s.get("page") != x[0]:
            return None
        return [[r["entry"], x[1], r["rank"], r["last_rank"] or 0, r["total"], r["event_total"] or 0] for r in s.get("results") or []]
    last = -(-everyone // PER_PAGE)
    plan = plan_pages(last, rnd)
    sure, deeper = [x for x in plan if x[0] <= SURE], [x for x in plan if x[0] > SURE]
    pages = [p for p in read.many(page, sure) if p]
    if len(pages) < 0.7 * len(sure):
        raise Stop(f"only {len(pages)} of {len(sure)} league pages could be read")
    if deeper and all(page(x) for x in deeper[:2]):
        more = [p for p in read.many(page, deeper) if p]
        pages += more if len(more) > 0.8 * len(deeper) else []
    rows = [r for p in pages for r in p]
    deepest = max(r[2] for r in rows)
    print(f"  {len(pages)} league pages, down to rank {deepest:,}")

    # 2. which columns are "before the gameweek"? Ask 30 managers spread over the ranks
    history = {}

    def past(i):
        if i not in history:
            history[i] = last_week(read(f"entry/{i}/history/"), gw)
        return history[i]
    ask = [rnd.choice(p) for p in pages[::max(1, len(pages) // 30)]]
    true = read.many(lambda r: past(r[0]), ask)
    known = [(r[2:], t) for r, t in zip(ask, true) if t]
    rk, live = columns([r for r, _ in known], [t for _, t in known])
    print(f"  FPL's table {'already includes' if live else 'doesn’t include'} this gameweek; rank before = {'last_rank' if rk else 'rank'}")
    r0, s0 = before_rows([r[2:] for r in rows], rk, live)
    pool = [(r[0], r[1], a) for r, a in zip(rows, r0) if a > 0]
    ranks, totals = list(r0), list(s0)

    # 3. the bottom of the table, if FPL doesn't serve pages that far down: managers at random
    if deepest < DEEP * everyone:
        ids = rnd.sample(range(1, int(everyone * 1.01)), 320)
        found = [(i, t) for i, t in zip(ids, read.many(past, ids)) if t]
        deep = [(i, t) for i, t in found if t[0] > deepest]
        if len(deep) < 40:
            raise Stop("the bottom of the table couldn't be read")
        pool = [x for x in pool if x[2] <= deepest] + [(i, everyone / len(found), t[0]) for i, t in deep]
        ranks += [t[0] for _, t in deep]
        totals += [t[1] for _, t in deep]
        print(f"  {len(deep)} managers at random below that")
    curve = make_curve(np.array(ranks), np.array(totals), everyone)

    # 4. draw by rank BEFORE the gameweek. Shuffled, so running out of time leaves a smaller sample, not a lopsided one
    n = MANAGERS
    drawn = [x for x in pool if rnd.random() < chance(x[2], n, everyone) * x[1]]
    drawn = list({x[0]: x for x in drawn}.values())
    rnd.shuffle(drawn)

    # 5. their teams. A manager's total before = total - (points - hits), all from one reply. For everyone who took a hit, last
    #    gameweek's row of his history instead, because FPL may not have taken the hit off yet. The first 40 and one in 40 of the rest
    #    are checked against that row too; if the first 40 don't agree, it's read for everybody (slower, so a smaller sample)
    checks, everybody = [], False

    def team(x):
        k, (i, _, rank) = x
        d = read(f"entry/{i}/event/{gw}/picks/")
        t, h = d and deadline_picks(d), (d or {}).get("entry_history") or {}
        if not t or h.get("event") != gw:
            return None
        cost = h.get("event_transfers_cost") or 0
        total = (h.get("total_points") or 0) - ((h.get("points") or 0) - cost)
        if cost or everybody or k < 40 or k % 40 == 0:
            was = past(i)
            if was is None:
                return None
            if not cost and not everybody:
                checks.append(was[1] == total)
            rank, total = was
        return [int(float(f"{rank:.3g}")), int(total), int(cost), CHIPS.get(d.get("active_chip"), ""), *t]
    line = list(enumerate(drawn))
    if not any(teams := read.many(team, line[:8])):
        raise Stop("teams aren't open yet")
    teams += read.many(team, line[8:40])
    if np.mean(checks or [0]) < .9:
        everybody, checks = True, []
        print("  FPL's totals don't match last week's yet: reading every manager's history")
    teams = [t for t in teams + read.many(team, line[40:]) if t]
    if len(teams) < FEWEST:
        raise Stop(f"only {len(teams)} of {len(drawn)} teams could be read")
    if not everybody and np.mean(checks) < .9:
        raise Stop(f"totals before the gameweek don't match last week's ({sum(checks)} of {len(checks)})")
    # 6. does it hang together? Managers' totals, looked up on the curve, should give their own ranks
    off = np.median(np.abs(np.log10(rank_at(curve, [t[1] for t in teams])) - np.log10([t[0] for t in teams])))
    if len(curve) < 100 or off > .04:
        raise Stop(f"the totals and ranks don't fit together (typically {10 ** off - 1:.0%} out)")
    rnd.shuffle(teams)
    print(f"  {len(teams)} of {len(drawn)} teams, {sum(t[2] > 0 for t in teams)} with hits, {sum(checks)} of {len(checks)} totals checked, ranks typically {10 ** off - 1:.1%} out")
    return dict(v=1, gw=gw, made=datetime.now(timezone.utc).isoformat(timespec="seconds"), managers=everyone, curve=curve, teams=teams)


def run(out, site=None, get=None, minutes=MINUTES, seed=None, reader=Reader):
    """Copy the live site's file when it's already for this gameweek, otherwise make it. Returns what happened, for the log."""
    out, get = Path(out), get or http()
    out.unlink(missing_ok=True)                                    # never publish one that happened to be lying about
    old = None
    for _ in range(2 if site else 0):
        try:
            code, d = get(f"{site.rstrip('/')}/ranksample.json?run={int(time.time())}")
            old = d if code == 200 and isinstance(d, dict) and d.get("teams") else None
            if code in (200, 404):
                break
        except Exception:                                          # noqa: BLE001  look once more; without it, a new one is made
            pass

    def keep(why):
        out.write_text(json.dumps(old, separators=(",", ":")))
        return why
    read = reader(get, minutes)
    boot = read("bootstrap-static/")
    if not boot:
        return keep("FPL didn't answer: kept the site's file") if old else "FPL didn't answer"
    cur = next((e for e in boot["events"] if e.get("is_current")), None)
    if not cur:
        return "no gameweek has started"
    gw = cur["id"]
    if old and old.get("gw") == gw:
        return keep(f"GW{gw}: the site already has it")
    if cur.get("finished") and cur.get("data_checked"):
        return f"GW{gw} is over"
    if gw == 1:
        return "GW1: nobody has a rank yet"
    print(f"Rank sample for GW{gw}")
    try:
        text = json.dumps(build(read, gw, int(boot["total_players"]), seed), separators=(",", ":"), allow_nan=False)
    finally:
        print(f"  {read.reads} requests, {read.errors} errors, {minutes * 60 - read.left():.0f} seconds")
    out.write_text(text)
    return f"GW{gw}: made ({len(text) // 1024} KB)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "site" / "ranksample.json"))
    ap.add_argument("--site", help="the live site's address: its file is kept when it's already for this gameweek")
    ap.add_argument("--minutes", type=float, default=MINUTES)
    a = ap.parse_args()
    try:
        print("Rank sample:", run(a.out, a.site, minutes=a.minutes))
    except Stop as e:
        print(f"::warning::No rank sample this time: {e}")
    except Exception as e:                                         # noqa: BLE001  only the kind of error: its text could hold a manager's address
        import traceback
        where = traceback.extract_tb(e.__traceback__)[-1]
        print(f"::warning::No rank sample this time: {type(e).__name__} at {Path(where.filename).name}:{where.lineno}")


if __name__ == "__main__":
    main()
