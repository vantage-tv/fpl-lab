"""Who starts? Collected before each deadline and scored afterwards (research only: nothing here moves a projection).

Three jobs, all run after the engine (python engine/flag_watch.py), none of which can stop a data run:
1. research/flags/gwN.json: FPL's injury flags (status, chance of playing, date of the news) for everyone who isn't fully
   available, and our own chance that each player starts. Each run replaces it until the deadline, so the last one stands.
2. research/lineups/gwN.json: Touchline Wire's predicted elevens (touchlinewire.com, free with a credit and a link; ours is
   on the About page). One request a run, and only in the last 36 hours before a deadline. Names are matched to FPL's
   players of that club; a name that fits nobody, or more than one, is saved as it came and never guessed.
3. research/lineups/report.md: once a gameweek is over, our eleven likeliest starters a club and theirs, against who
   really started.

Nothing is saved once the deadline has passed.

Touchline Wire's reply: the address (GET /api/v1/lineups, all clubs at once, no key) comes from the source of their own
connector (github.com/touchlinewire/touchlinewire-mcp). The names of the fields inside couldn't be checked when this was
written, so parse_lineups looks for elevens under every likely name and, if it finds none, prints what the reply holds.
"""
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fpl_engine as E  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "site" / "data.json"
FLAGS, LINEUPS = ROOT / "research" / "flags", ROOT / "research" / "lineups"
THEIRS = "https://touchlinewire.com/api/v1/lineups"
UA = {"User-Agent": "fpl-lab (hobby project, one request a run near a deadline)", "Accept": "application/json"}
WITHIN = timedelta(hours=36)


def stamp(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc(text):
    return datetime.fromisoformat(str(text).replace("Z", "+00:00"))


def clock():
    return datetime.now(timezone.utc)


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))


def fpl(path):
    r = E.fpl_session().get(f"{E.API}/{path}", timeout=30)
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------- who and when
def coming(D, boot):
    """(gameweek, deadline) of the round the projections are for. FPL's own deadline wins over the one in our data."""
    gw = (D["meta"].get("gws") or [None])[0]
    at = {d["gw"]: d["at"] for d in D["meta"].get("deadlines") or []}
    at.update({e["id"]: e["deadline_time"] for e in (boot or {}).get("events", []) if e.get("deadline_time")})
    return gw, utc(at[gw]) if gw in at else None


def squads(D, boot):
    """{club id: [player]} with every name FPL has for him, from FPL's live list, or ours if FPL didn't answer."""
    out = {}
    if boot:
        rows = [dict(id=e["id"], t=e["team"], names=[f"{e.get('first_name') or ''} {e.get('second_name') or ''}", e.get("web_name") or "", e.get("known_name") or ""])
                for e in boot["elements"] if e.get("status") != "u"]
    else:
        rows = [dict(id=p["id"], t=p["t"], names=[p.get("fn") or "", p["n"]]) for p in D["players"] if p.get("st") != "u"]
    for r in rows:
        out.setdefault(r["t"], []).append(r)
    return out


def club_finder(D):
    teams = pd.DataFrame([dict(id=t["id"], name=t["name"], short_name=t["short"]) for t in D["teams"]])
    look = E.team_lookup(teams)
    def find(x):
        if isinstance(x, dict):
            return next((c for c in (find(x.get(k)) for k in ("name", "slug", "short_name", "code")) if c), None)
        if not isinstance(x, str):
            return None
        k = E._team_key(re.sub(r"[-_]+", " ", x))
        return look.get(k) or look.get(re.sub(r"\b(a?fc)\b", "", k).strip())
    return find


# ---------------------------------------------------------------- 1. flags and our own starters
def starters_now(D):
    """{player id: [club, position, start chance, chance of 60+ if fit, fitness, rotation factor, expected minutes if fit]}.
    The start chance is the product of the middle three: our model has no separate figure for starting, and 60+ minutes is
    the closest it gets (it counts a starter taken off before the hour as a miss)."""
    out = {}
    for p in D["players"]:
        p60, av = p.get("p60"), (p.get("av") or [1.0])[0]
        if not p.get("next") or not p60:
            continue
        rot = (p["next"] or {}).get("rot") or 1.0
        out[str(p["id"])] = [p["t"], p["pos"], round(min(1.0, p60 * av * rot), 3), p60, av, rot, p.get("mins")]
    return out


def flags_now(D, boot):
    """{player id: [status, chance of playing next round, date of the news]} for everyone not fully available."""
    out = {}
    for e in (boot or {}).get("elements", []):
        chance = e.get("chance_of_playing_next_round")
        if e.get("status") not in ("a", "u") or (e.get("status") == "a" and chance not in (None, 100)):
            out[str(e["id"])] = [e["status"], chance, (e.get("news_added") or "")[:16] or None]
    if not boot:                                               # FPL didn't answer: the engine's copy has no chance or date
        out = {str(p["id"]): [p["st"], None, None] for p in D["players"] if p.get("st") not in ("a", "u", None)}
    return out


def save_flags(D, boot, now=clock, folder=FLAGS):
    gw, dl = coming(D, boot)
    if not dl or now() >= dl:
        print(f"Flags: GW{gw}'s deadline {'has passed' if dl else 'is not known'}, nothing saved")
        return None
    snap = dict(gw=gw, deadline=stamp(dl), saved=stamp(now()), projections=D["meta"]["generated"], model=D["meta"].get("model_version"),
                source="FPL, live" if boot else "our last data run", flags=flags_now(D, boot), starters=starters_now(D))
    checked = {str(p["id"]): [p["hand"]["a"], p["hand"]["m"], p["hand"]["p60"]] for p in D["players"] if p.get("hand")}
    if checked:                                                # minutes checked by hand; `starters` above is always the model alone
        snap["hand"] = checked
    save(folder / f"gw{gw}.json", snap)
    print(f"Flags: GW{gw} saved, {len(snap['flags'])} players flagged, {len(snap['starters'])} with a start chance")
    return snap


# ---------------------------------------------------------------- 2. Touchline Wire's elevens
FOLD = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "ð": "d", "ß": "ss", "æ": "ae", "œ": "oe", "þ": "th", "ı": "i"})


def fold(name):
    """Lower case, no accents or punctuation: “N’Golo Ødegaard-Smith” becomes “ngolo odegaard smith”."""
    s = unicodedata.normalize("NFKD", str(name).lower().translate(FOLD))
    s = re.sub(r"['’`´]", "", "".join(c for c in s if not unicodedata.combining(c)))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def match_name(name, squad):
    """The one player in the club this name can be, or None. In order: the same name; every word of it in his full name
    (a single letter counts as an initial); the same surname with the same first initial, for “Matty” and “Matthew”. Each
    only if exactly one player fits."""
    k = fold(name).split()
    if not k:
        return None
    people = [(p["id"], [fold(n).split() for n in p["names"] if n.strip()]) for p in squad]
    one = lambda ids: ids[0] if len(ids) == 1 else None
    same = [i for i, ns in people if any(sorted(k) == sorted(n) for n in ns)]
    if len(k) == 1:                                            # “Miley” with two Mileys at the club is a guess, whatever FPL calls them
        same = same + [i for i, ns in people if i not in same and any(n[-1] == k[0] for n in ns)]
    if same:
        return one(same)
    def within(ns):
        words = {w for n in ns for w in n}
        return any(len(w) > 1 for w in k) and all(w in words if len(w) > 1 else any(x[0] == w for x in words) for w in k)
    some = [i for i, ns in people if within(ns)]
    if some:
        return one(some)
    if len(k) < 2:
        return None
    surname = [(i, ns) for i, ns in people if any(n[-1] == k[-1] for n in ns)]
    return surname[0][0] if len(surname) == 1 and surname[0][1][0][0][0] == k[0][0] else None


key = lambda k: re.sub(r"[^a-z0-9]", "", str(k).lower())
ELEVEN = ("starters", "startingxi", "starting11", "startingeleven", "startinglineup", "startxi", "predictedxi", "predictedstarters",
          "predictedstarting11", "predictedstartingxi", "predictedlineup", "xi", "lineup", "players")
CLUB = ("club", "team", "clubname", "teamname", "clubslug", "teamslug", "slug", "shortname", "name")
START = ("startpct", "startpercent", "startpercentage", "startprobability", "startchance", "startconfidence", "probability", "confidence")


def pick(d, names, kind=(str, int, float)):
    by = {key(k): v for k, v in d.items()}
    return next((by[n] for n in names if isinstance(by.get(n), kind) and not isinstance(by.get(n), bool)), None)


def eleven(v):
    """[(name, start chance or None)] from a list of names or players, or lists of them by position. None if it isn't one."""
    if isinstance(v, dict):
        v = [x for part in v.values() if isinstance(part, list) for x in part]
    if not isinstance(v, list):
        return None
    out = []
    for x in v:
        if isinstance(x, str):
            out.append((x, None))
        elif isinstance(x, dict):
            who = x.get("player") if isinstance(x.get("player"), dict) else x
            name = pick(who, ("name", "playername", "fullname", "webname", "player"), str)
            if any(key(k) in ("starter", "isstarter", "starting") and b is False for k, b in x.items()):
                continue                                       # a whole squad with the subs marked
            pct = pick(x, START, (int, float))
            if name:
                out.append((name, None if pct is None else round(pct / 100 if pct > 1 else float(pct), 3)))
    return out if len(out) >= 7 else None


def gameweek_in(d):
    g = pick(d, ("gameweek", "gw", "matchweek", "round"))
    m = re.search(r"\d+", str(g)) if g is not None else None
    return int(m.group()) if m else None


def parse_lineups(reply, find):
    """Every eleven in the reply: [dict(club, gw, formation, conf, at, names)]. Clubs are recognised by name, slug or the
    key they sit under; an eleven whose club can't be told is returned with club None so it can be reported."""
    out = []
    def walk(x, club=None, gw=None, sides=None):
        if isinstance(x, list):
            for y in x:
                walk(y, club, gw, sides)
            return
        if not isinstance(x, dict):
            return
        by = {key(k): v for k, v in x.items()}
        club = next((c for c in (find(by.get(k)) for k in CLUB) if c), None) or club
        gw = gameweek_in(x) or gw
        sides = {s: next((c for c in (find(by.get(s + e)) for e in ("team", "club", "")) if c), (sides or {}).get(s)) for s in ("home", "away")}
        for k in ELEVEN:
            names = eleven(by.get(k))
            if names:
                out.append(dict(club=club, gw=gw, formation=pick(x, ("formation", "predictedformation"), str), conf=pick(x, ("confidence", "tacticalconfidence", "aitacticalconfidence")),
                                at=pick(x, ("updatedat", "lastupdated", "updated", "generatedat"), str), names=names))
                return
        for k, y in x.items():
            walk(y, sides.get(key(k)) or find(k) or club, gw, sides)
    meta = reply.get("meta") if isinstance(reply, dict) else None
    walk(reply, gw=gameweek_in(meta) if isinstance(meta, dict) else None)
    return out


def outline(x, depth=0):
    """The names of the fields in a reply, for the log, when nothing in it could be read."""
    if isinstance(x, dict):
        return "{" + ", ".join(k + (": " + outline(v, depth + 1) if depth < 3 and isinstance(v, (dict, list)) else "") for k, v in list(x.items())[:12]) + "}"
    return f"[{len(x)} x {outline(x[0], depth + 1) if x else '-'}]" if isinstance(x, list) else type(x).__name__


def fetch_theirs():
    import requests
    r = requests.get(THEIRS, headers=UA, timeout=40)
    r.raise_for_status()
    return r.json()


def save_lineups(D, boot, now=clock, get=fetch_theirs, folder=LINEUPS):
    gw, dl = coming(D, boot)
    if not dl or not dl - WITHIN <= now() < dl:
        print(f"Line-ups: only asked for in the {WITHIN.total_seconds() / 3600:.0f} hours before a deadline")
        return None
    reply = get()
    if now() >= dl:                                            # it answered after the deadline: too late to count as a prediction
        print("Line-ups: the deadline passed while waiting, nothing saved")
        return None
    find, squad = club_finder(D), squads(D, boot)
    names = {t["id"]: t["short"] for t in D["teams"]}
    path = folder / f"gw{gw}.json"
    clubs, fresh = (load(path) or {}).get("clubs") or {}, set()
    found = parse_lineups(reply, find)
    if not found:
        print("Line-ups: no elevens found in the reply. What it holds:", outline(reply)[:900])
        return None
    for x in found:
        who = names.get(x["club"], "an unknown club")
        if not x["club"] or str(x["club"]) in fresh:
            print(f"Line-ups: skipped an eleven for {who} ({'second one' if x['club'] else x['names'][0][0] + '...'})")
            continue
        if x["gw"] and x["gw"] != gw:
            print(f"Line-ups: {who} is for GW{x['gw']}, not GW{gw}: skipped")
            continue
        if len(x["names"]) != 11:
            print(f"Line-ups: {who} has {len(x['names'])} names, not 11: skipped")
            continue
        ids = [match_name(n, squad.get(x["club"], [])) for n, _ in x["names"]]
        ids = [i if ids.count(i) == 1 else None for i in ids]  # two names for one player: neither is safe
        missing = [n for (n, _), i in zip(x["names"], ids) if i is None]
        if missing:
            print(f"Line-ups: {who}: no safe match for {', '.join(missing)}")
        fresh.add(str(x["club"]))
        clubs[str(x["club"])] = dict(at=stamp(now()), formation=x["formation"], conf=x["conf"], theirs_at=x["at"], ids=[i for i in ids if i],
                                     start={str(i): s for i, (_, s) in zip(ids, x["names"]) if i and s is not None}, missing=missing)
    if not fresh:
        return None
    snap = dict(gw=gw, deadline=stamp(dl), saved=stamp(now()), source="Touchline Wire, https://touchlinewire.com", clubs=clubs)
    save(path, snap)
    print(f"Line-ups: GW{gw} saved for {len(fresh)} clubs, {sum(len(clubs[c]['ids']) for c in fresh)} of {11 * len(fresh)} players matched")
    return snap


# ---------------------------------------------------------------- 3. afterwards
def our_eleven(starters):
    """{club: ids}: the likeliest goalkeeper and the ten likeliest others."""
    by = {}
    for pid, (club, pos, chance, *_) in starters.items():
        by.setdefault(club, []).append((pos != 1, -chance, int(pid)))
    out = {}
    for club, rows in by.items():
        keep, field = [r[2] for r in sorted(rows) if not r[0]][:1], [r[2] for r in sorted(rows) if r[0]][:10]
        if len(keep) + len(field) == 11:
            out[str(club)] = keep + field
    return out


def who_started(live, club_of):
    """{club: ids} from FPL's gameweek file. Only clubs with exactly eleven starters who each started once: a club with
    two matches or none that week can't be scored fairly and is left out."""
    by, twice = {}, set()
    for e in live["elements"]:
        n, club = (e.get("stats") or {}).get("starts") or 0, club_of.get(str(e["id"]))
        if n and club:
            by.setdefault(str(club), []).append(e["id"])
            if n > 1:
                twice.add(str(club))
    return {c: ids for c, ids in by.items() if len(ids) == 11 and c not in twice}


def score(flags, theirs, started):
    """One row a club: [club, ours right of 11, theirs right of 11 or None]. Theirs counts only when all eleven of their
    names were matched, so a name we couldn't place never costs them a point."""
    ours, rows = our_eleven(flags["starters"]), []
    for club, ids in sorted(started.items(), key=lambda kv: int(kv[0])):
        if club in ours:
            t = ((theirs or {}).get("clubs") or {}).get(club)
            whole = t and len(t["ids"]) == 11 and utc(t["at"]) < utc(flags["deadline"])
            rows.append([int(club), len(set(ours[club]) & set(ids)), len(set(t["ids"]) & set(ids)) if whole else None])
    return rows


def report(D, boot, get=fpl, flags=FLAGS, lineups=LINEUPS, now=clock):
    over = {e["id"] for e in (boot or {}).get("events", []) if e.get("finished") and e.get("data_checked")}
    club_now = {str(e["id"]): e["team"] for e in (boot or {}).get("elements", [])}
    started, weeks = load(lineups / "started.json") or {}, []
    for f in sorted(flags.glob("gw*.json"), key=lambda p: int(p.stem[2:])):
        s = load(f)
        if not s or utc(s["saved"]) >= utc(s["deadline"]):
            continue
        gw = s["gw"]
        if str(gw) not in started:
            if gw not in over:
                continue
            started[str(gw)] = who_started(get(f"event/{gw}/live/"), {**club_now, **{i: r[0] for i, r in s["starters"].items()}})
            save(lineups / "started.json", started)
        rows = score(s, load(lineups / f"gw{gw}.json"), started[str(gw)])
        if rows:
            weeks.append((gw, rows))
    if not weeks:
        print("Line-ups: no finished gameweeks to score yet")
        return None
    mean = lambda v: sum(v) / len(v) if v else None
    show = lambda v: "–" if v is None else f"{v:.2f} ({v / 11:.0%})"
    everyone = [r for _, rows in weeks for r in rows]
    both = [r for r in everyone if r[2] is not None]
    a, b, c = mean([r[1] for r in everyone]), mean([r[1] for r in both]), mean([r[2] for r in both])
    lines = ["# Who starts? Our likeliest elevens against Touchline Wire’s\n",
             f"Updated {now():%d %b %Y}. {len(weeks)} gameweek{'s' if len(weeks) != 1 else ''} scored, right players out of 11 a club. "
             "Both were saved before the deadline. Nothing here moves a projection, and a few weeks prove little.\n",
             f"Ours, every club: **{show(a)}** over {len(everyone)} line-ups.",
             f"The same line-ups for both: ours **{show(b)}**, theirs **{show(c)}** over {len(both)}.\n" if both else "No complete predicted line-ups to compare with yet.\n",
             "| GW | Clubs scored | Ours | Compared | Ours there | Theirs there |\n|---|---|---|---|---|---|"]
    for gw, rows in weeks:
        k = [r for r in rows if r[2] is not None]
        lines.append(f"| {gw} | {len(rows)} | {show(mean([r[1] for r in rows]))} | {len(k)} | {show(mean([r[1] for r in k]))} | {show(mean([r[2] for r in k]))} |")
    lines += ["\nOurs is the goalkeeper and the ten others we give the best chance of 60+ minutes, after fitness and rotation. "
              "Clubs with two matches or none in a gameweek are left out. A club is compared only when all eleven of their names could be matched to FPL’s players.",
              "\nPredicted line-ups: [Touchline Wire](https://touchlinewire.com)."]
    lineups.mkdir(parents=True, exist_ok=True)
    (lineups / "report.md").write_text("\n".join(lines) + "\n")
    print(f"Line-ups report: {len(weeks)} gameweeks; ours {show(a)}" + (f"; on the same {len(both)}: ours {show(b)}, theirs {show(c)}" if both else ""))
    return weeks


def main():
    D = json.loads(DATA.read_text())
    try:
        boot = fpl("bootstrap-static/")
    except Exception as e:  # noqa: BLE001
        print(f"Flags: FPL didn't answer ({type(e).__name__}), using the engine's copy")
        boot = None
    for step in (save_flags, save_lineups, report):
        try:
            step(D, boot)
        except Exception as e:  # noqa: BLE001 - research only: never fail the data run
            print(f"{step.__name__} failed: {type(e).__name__}: {e}", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"Flag watch failed: {e}", file=sys.stderr)
