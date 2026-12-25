"""The owner's Minutes check, for every visitor (.github/workflows/minutes.yml; the engine applies the answers).

How it travels: in the app, the owner's device opens a new GitHub issue that's already filled in. Creating it starts the
workflow, which runs this file twice:
  python engine/minutes_check.py allowed    is this from someone who can write to the repository? (a job that can only read)
  python engine/minutes_check.py save       read the list, save research/minutes/gwN.json on the main branch, start a data
                                            run, answer on the issue and close it
and, after every data run:
  python engine/minutes_check.py report     research/minutes/report.md: did the answers beat the model?

Safety. Anyone can open an issue here, so nothing in one is trusted. Both the person who wrote the issue and the person
whose action started the run must be able to write to the repository, checked with GitHub each time. The message is read
from GitHub's event file, never put into a shell command, and has to match the format exactly or none of it counts.
Nothing from it is ever printed or repeated back: names in the answers come from our own player list. This file uses only
Python's standard library, so the job that can write to the repository installs nothing.

Each message is the whole list for the gameweek: it replaces the one before, so taking a player off means sending the
list again without him. If two arrive together, the one written later wins, whichever is handled first.

When an answer stops counting (`standing`, worked out afresh by every data run):
- FPL's status or news for the player isn't what it was when he was answered, or FPL has dated newer news.
- FPL says he's out for this gameweek. That always wins, whether the flag is older or newer than the answer.
- The deadline: a file only ever counts for its own gameweek, and data runs after a deadline are about the next one.
A "doubtful" flag that was already there when he was answered doesn't cancel anything: the answer replaces it, which is
the point of asking.
"""
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "research/minutes"
FPL = "https://fantasy.premierleague.com/api/bootstrap-static/"
UA = {"User-Agent": "Mozilla/5.0 (FPL Lab)"}
ANSWERS = ("start", "half", "bench", "out")
WORDS = {"start": "starts", "half": "50–50", "bench": "bench", "out": "out"}
MAX_PLAYERS = 40
MAX_BODY = 8000
CLOSE = timedelta(minutes=10)     # too near a deadline for a data run to finish, and FPL's own site closes around it
P60_MAX = (0, 0.99, 0.95, 0.95, 0.95)   # by position: nobody is certain. 5% to 9% of outfield starters go off before the hour (both seasons)
TITLE = "Minutes check: GW"       # the workflow looks at nothing else


# ---------------------------------------------------------------- what an answer means
def minutes_for(pos, answer):
    """The minutes each answer stands for by itself, as sent in the message: the same figures as mckFull in site/index.html (a test compares the two)."""
    return {"start": (0, 90, 85, 80, 75)[pos], "half": 45, "bench": (0, 0, 10, 15, 15)[pos], "out": 0}[answer]


def chances(m, pos):
    """(chance of 60+ minutes, chance of 1 to 59) for a number of minutes, by the rule "Your minutes" uses in the app
    (minutesPoints), except that nobody gets more than P60_MAX."""
    p60 = max(0.0, min(P60_MAX[pos], (m - 30) / 45))
    return round(p60, 3), round(1 - p60, 3) if m > 0 else 0.0


def halfway(answer, pos, model, mins):
    """What an answer counts as: halfway between what it says and what the model alone had, for the chance of 60+ minutes (`model`)
    and the minutes (`mins`), both with fitness and rotation in them. Tested on three seasons with made-up answers for the 8 and
    16 least certain players a week: halfway beat putting the answer in place of ours whether answers were right 70%, 80%, 90%
    or 97% of the time, and replacing was worse than no answers at all below about 90%. "Starts" never lowers a player we
    already expected to start, and "Bench" never adds minutes. "Out" is for players known to be out, so it counts in full.
    mckHalf in site/index.html is the same."""
    full = minutes_for(pos, answer)
    if full == 0:
        return dict(m=0, p60=0.0, p1=0.0)
    said, q = {"start": P60_MAX[pos], "half": 0.5, "bench": 0.0}[answer], min(1.0, max(0.0, model))
    p60, m = (said + q) / 2, (full + mins) / 2
    if answer == "start":
        p60, m = max(p60, q), max(m, mins)
    elif answer == "bench":
        m = min(m, mins)
    p60 = round(p60, 3)
    return dict(m=int(m + 0.5), p60=p60, p1=round(1 - p60, 3))


def text(v):
    return "" if v is None or v != v else str(v)


def mark(status, news):
    """A short mark for a player's news, to tell whether it has changed (32-bit FNV-1a; mckMark in the app is the same)."""
    h = 2166136261
    for b in f"{text(status) or 'a'}|{text(news)}".encode():
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return f"{h:08x}"


def utc(v):
    t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("a time without a time zone")
    return t


def stamp(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clock():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- reading the message
class Refused(Exception):
    """Why a message can't be used, in words for the person who sent it."""


BLOCK = re.compile(r"^```fpl-minutes\n(.*?)\n```$", re.M | re.S)
HEAD = re.compile(r"v1 GW([1-9][0-9]?)")
ROW = re.compile(r"([1-9][0-9]{0,4}) \| ([^|\x00-\x1f\x7f]{1,40}) \| (start|half|bench|out) \| ([0-9]{1,2}) \| ([0-9a-f]{8})")


def ours(body):
    return isinstance(body, str) and "```fpl-minutes" in body


def parse(body):
    """(gameweek, [(player id, name, answer, minutes, news mark)]) or Refused. Strict: one line that isn't right and none of
    it counts, because a list that was cut short or changed by hand shouldn't half work."""
    if not isinstance(body, str) or len(body) > MAX_BODY:
        raise Refused("The message is too long.")
    found = BLOCK.findall(body.replace("\r\n", "\n"))
    if len(found) != 1 or body.count("```fpl-minutes") != 1:
        raise Refused("The list isn’t complete.")
    head, *lines = found[0].split("\n")
    m = HEAD.fullmatch(head)
    if not m:
        raise Refused("The list doesn’t start with its gameweek.")
    rows = []
    if lines != ["none"]:                                      # an empty list, on purpose: take every answer back
        for i, line in enumerate(lines, 1):
            r = ROW.fullmatch(line)
            if not r:
                raise Refused(f"Line {i} of the list isn’t in the right form.")
            rows.append((int(r[1]), r[2], r[3], int(r[4]), r[5]))
    if len(rows) > MAX_PLAYERS:
        raise Refused(f"That’s {len(rows)} players. The most is {MAX_PLAYERS}.")
    if len({r[0] for r in rows}) != len(rows):
        raise Refused("The same player is in the list twice.")
    return int(m[1]), rows


def same_name(a, b):
    f = lambda s: unicodedata.normalize("NFC", s).replace("'", "’").strip()
    return f(a) == f(b)


def check(gw, rows, now_gw, deadline, players, now):
    """The answers worth saving and the ones left out: ({id: answer}, [(name, why)]). players: {id: dict(n, names, pos, st,
    news, added)} from FPL and our own data. Refused if anything about the list as a whole is wrong."""
    if gw != now_gw:
        raise Refused(f"The list is for GW{gw}, but the next deadline is GW{now_gw}’s.")
    if deadline is None:
        raise Refused(f"GW{gw}’s deadline isn’t known, so it can’t be used safely.")
    if now >= deadline:
        raise Refused(f"GW{gw}’s deadline has passed.")
    if now >= deadline - CLOSE:
        raise Refused(f"GW{gw}’s deadline is less than {CLOSE.seconds // 60} minutes away, too close to update the site.")
    keep, left = {}, []
    for i, (pid, name, a, m, news) in enumerate(rows, 1):
        p = players.get(pid)
        if not p or not any(same_name(name, n) for n in p["names"]):
            raise Refused(f"Line {i}: that player number and name don’t belong together.")
        if m != minutes_for(p["pos"], a) or (a == "bench" and p["pos"] == 1):
            raise Refused(f"Line {i}: the minutes for {p['n']} don’t fit the answer.")
        if mark(p["st"], p["news"]) != news:
            left.append((p["n"], "FPL’s news about him isn’t what the app showed you. Wait for the site to update, then check him again"))
            continue
        keep[str(pid)] = dict(n=p["n"], a=a, m=m, at=stamp(now), news=news, added=p.get("added"))
    return keep, left


# ---------------------------------------------------------------- does an answer still stand? (used by the engine)
def standing(saved, gw, season, deadline, now, players):
    """The answers that count right now: ({id: dict(a, m, p60, p1, at)}, [dict(id, a, why)]).
    players: {id: dict(pos, st, news, added, out)}; out: FPL gives him no chance of playing this gameweek."""
    if not isinstance(saved, dict) or saved.get("gw") != gw or saved.get("season") != season or deadline is None or now >= deadline:
        return {}, []
    on, off = {}, []
    for k, c in (saved.get("checks") or {}).items():
        pid, p = int(k), players.get(int(k))
        if c.get("a") not in ANSWERS:
            continue
        drop = lambda why: off.append(dict(id=pid, a=c["a"], why=why))
        if not p:
            drop("he isn’t in FPL’s list any more")
        elif mark(p["st"], p["news"]) != c.get("news") or later(p.get("added"), c.get("added")):
            drop("FPL’s news about him has changed since")
        elif p.get("out") and c["a"] != "out":
            drop("FPL says he’s out")
        else:
            m = minutes_for(p["pos"], c["a"])
            p60, p1 = chances(m, p["pos"])
            on[pid] = dict(a=c["a"], m=m, p60=p60, p1=p1, at=stamp(utc(c["at"])))
    return on, off


def later(new, old):
    """Is FPL's date on the news newer than the one saved with the answer? This catches news that changed and changed back.
    Missing on either side: can't tell, so go by the news itself."""
    try:
        return utc(new) > utc(old)
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- GitHub
class GitHub:
    def __init__(self, repo, token, api="https://api.github.com"):
        self.base, self.token = f"{api}/repos/{repo}", token

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                                              "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "fpl-lab"})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
        return json.loads(raw) if raw else None


def can_write(user, gh):
    """Can this person write to the repository? Asks GitHub for the permission itself: the "association" that comes with an
    issue can be wrong for members of an organisation. Anything unexpected means no."""
    login, uid = (user or {}).get("login"), (user or {}).get("id")
    if (user or {}).get("type") != "User" or not isinstance(login, str) or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", login):
        return False
    try:
        r = gh.call("GET", f"/collaborators/{urllib.parse.quote(login, safe='')}/permission")
        return r["permission"] in ("admin", "write") and r["user"]["id"] == uid
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"Couldn't check permission: {type(e).__name__}")
        return False


def allowed(event, gh):
    """Act on this event? Only for our own kind of message, in an ordinary issue, written AND set off by people who can
    write to the repository. (Without the second half, the owner tidying a stranger's title would publish his list.)"""
    issue = event.get("issue") or {}
    if event.get("action") not in ("opened", "edited") or issue.get("pull_request") is not None or not str(issue.get("title") or "").startswith(TITLE) or not ours(issue.get("body")):
        return False
    author, sender = issue.get("user") or {}, event.get("sender") or {}
    return can_write(author, gh) and (author.get("id") == sender.get("id") or can_write(sender, gh))


# ---------------------------------------------------------------- what's true right now
def get_json(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                return json.load(r)
        except (OSError, ValueError) as e:
            print(f"{url.split('?')[0]}: {type(e).__name__}")
            if i < tries - 1:
                time.sleep(3 * (i + 1))
    return None


def world(site, get=get_json):
    """(coming gameweek, its deadline, players) from our published data and FPL. FPL's own figures win; without FPL we use
    ours, and the next data run checks the news again before anything counts."""
    D = get(f"{site}data.json?minutes={int(time.time())}")
    if not D:
        raise Refused("The site’s own data couldn’t be read just now. Please send it again in a few minutes.")
    if not D["meta"].get("season"):        # numbers made before this existed: the engine would never match the answers to a season
        raise Refused("The site’s numbers are too old for this. Please send it again after the next update.")
    gw = D["meta"]["gws"][0]
    at = {d["gw"]: d["at"] for d in D["meta"].get("deadlines") or []}
    people = {p["id"]: dict(n=p["n"], names=[p["n"]], pos=p["pos"], st=p["st"], news=p.get("news"), added=None) for p in D["players"]}
    boot = get(FPL)
    if boot:
        at.update({e["id"]: e["deadline_time"] for e in boot["events"] if e.get("deadline_time")})
        for e in boot["elements"]:
            p = people.get(e["id"])
            if p:
                p.update(names=[p["n"], e["web_name"]], st=e["status"], news=e.get("news"), added=e.get("news_added"))
    return gw, D["meta"]["season"], utc(at[gw]) if gw in at else None, people


# ---------------------------------------------------------------- saving
def git(root, *a):
    r = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"git {a[0]} failed: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


def read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def commit(root, branch, snap, tries=6, wait=2):
    """Put the list on the newest copy of the branch. Data runs push there too, so if someone got in between, start again
    from what's there now. False if a list written later has already been saved."""
    path = f"{FOLDER}/gw{snap['gw']}.json"
    git(root, "config", "user.name", "fpl-lab-bot")
    git(root, "config", "user.email", "actions@users.noreply.github.com")
    for i in range(tries):
        git(root, "fetch", "--quiet", "--depth=1", "origin", branch)
        git(root, "checkout", "--quiet", "--force", "--detach", "FETCH_HEAD")
        old = read(Path(root) / path)
        if old and old.get("season") == snap["season"] and old.get("sent") and utc(old["sent"]) > utc(snap["sent"]):
            return False
        (Path(root) / path).parent.mkdir(parents=True, exist_ok=True)
        (Path(root) / path).write_text(json.dumps(snap, separators=(",", ":"), ensure_ascii=False) + "\n")
        git(root, "add", "--", path)
        if not git(root, "status", "--porcelain", "--", path):
            return True
        git(root, "commit", "--quiet", "-m", f"Minutes checked by hand for GW{snap['gw']}")
        try:
            git(root, "push", "--quiet", "origin", f"HEAD:refs/heads/{branch}")
            return True
        except RuntimeError as e:
            print(f"Push {i + 1} didn't go through")
            if i == tries - 1:
                raise e
            time.sleep(wait * (i + 1))


def answer(keep, left, gw, started):
    """The reply on the issue."""
    say = lambda c: f"- {c['n']}: {WORDS[c['a']]} ({c['m']} minutes)"
    out = [f"Saved for GW{gw}: {len(keep)} player{'' if len(keep) == 1 else 's'} checked by hand." if keep else f"Saved for GW{gw}: no players checked by hand, so our model’s own minutes count."]
    out += [say(c) for c in keep.values()]
    if left:
        out += ["", "Left out:"] + [f"- {n}: {why}" for n, why in left]
    out += ["", "The site updates in about 10 minutes." if started else "The update couldn’t be started from here. The next data run will pick this up."]
    if keep:
        out += ["Each one stops counting at the deadline, or sooner if FPL’s news about him changes. If FPL says he’s out, that wins."]
    return "\n".join(out)


def save(event, gh, root=ROOT, branch="main", site="https://fpllab.co.uk/", now=clock, get=get_json):
    issue = event["issue"]
    n = int(issue["number"])
    try:
        gw, rows = parse(issue["body"])
        now_gw, season, deadline, people = world(site, get)
        keep, left = check(gw, rows, now_gw, deadline, people, now())
        sent = issue.get("updated_at") if event["action"] == "edited" else issue.get("created_at")
        snap = dict(gw=gw, season=season, deadline=stamp(deadline), saved=stamp(now()), sent=stamp(utc(sent)), issue=n, checks=keep)
        if commit(root, branch, snap):
            started = start_run(gh, branch)
            reply, ok = answer(keep, left, gw, started), True
        else:
            reply, ok = "Nothing changed: a newer list has already been saved.", True
    except Refused as e:
        reply, ok = f"Nothing was saved. {e}\n\nTo try again, open Minutes check in the app and send it from there.", False
    except Exception as e:  # noqa: BLE001 - always answer: silence on a phone looks like success
        print(f"::error::Minutes check failed: {type(e).__name__}")
        reply, ok = "Nothing was saved: something went wrong at our end. Please send it again in a few minutes.", None
    print("Saved" if ok else "Not saved")
    gh.call("POST", f"/issues/{n}/comments", {"body": reply})
    gh.call("PATCH", f"/issues/{n}", {"state": "closed", "state_reason": "completed" if ok else "not_planned"})
    return ok


def start_run(gh, branch):
    """Ask for a data run. It joins the same queue as every other run that publishes. GitHub keeps only the newest of those
    waiting: another data run would use these answers too, since each reads the branch as it is when it starts. A live-scores
    run would push it out, but those only happen while matches are on; the next data run then picks the answers up."""
    try:
        gh.call("POST", "/actions/workflows/update.yml/dispatches", {"ref": branch})
        return True
    except OSError as e:
        print(f"::warning::The data run couldn't be started: {type(e).__name__}")
        return False


# ---------------------------------------------------------------- afterwards: did the answers beat the model?
def report(D, path):
    """research/minutes/report.md from data.json's meta.hand.record: the checked players only, as published before each
    deadline, with the model's own figures from the same run beside them."""
    rows = [r for r in ((D["meta"].get("hand") or {}).get("record") or [])]
    if not rows:
        print("Minutes report: no finished gameweek with players checked by hand yet")
        return None
    mean = lambda v: sum(v) / len(v)
    brier = lambda rs, k: mean([(r[k][0] - (r["was"][0] >= 60)) ** 2 for r in rs])
    miss = lambda rs, k: mean([abs(r[k][1] - r["was"][1]) for r in rs])
    line = lambda name, rs: (f"| {name} | {len(rs)} | {brier(rs, 'hand'):.3f} | {brier(rs, 'model'):.3f} | {miss(rs, 'hand'):.2f} | {miss(rs, 'model'):.2f} "
                             f"| {mean([r['hand'][1] for r in rs]):.2f} | {mean([r['model'][1] for r in rs]):.2f} | {mean([r['was'][1] for r in rs]):.2f} |")
    head = "| {} | Players | 60+ error, by hand | 60+ error, model | Points error, by hand | Points error, model | Points said by hand | Said by model | Actual |\n|---|---|---|---|---|---|---|---|---|"
    better = sum(abs(r["hand"][1] - r["was"][1]) < abs(r["model"][1] - r["was"][1]) for r in rows)
    out = ["# Minutes checked by hand: did they beat the model?\n",
           f"{len(rows)} answers in {len({r['gw'] for r in rows})} finished gameweeks. Checked players only, using the last figures saved before each deadline and "
           "what our model had for the same player in the same run. Lower is better. A few weeks prove little: about 100 answers are needed before a gap means much.\n",
           "“60+ error” is the Brier score: the average squared gap between the chance given to 60+ minutes and what happened (0 perfect, 0.25 a coin toss).\n",
           f"The answer was closer on points for **{better} of {len(rows)}**.\n", head.format("All")]
    out += [line("Everyone", rows)] + [line(WORDS[a].capitalize(), rs) for a in ANSWERS if (rs := [r for r in rows if r["a"] == a])]
    out += ["", head.format("GW")] + [line(f"GW{g}", [r for r in rows if r["gw"] == g]) for g in sorted({r["gw"] for r in rows})]
    out += ["", "| GW | Player | Answer | Chance of 60+: hand, model | Points: hand, model | Minutes | Points |", "|---|---|---|---|---|---|---|"]
    out += [f"| {r['gw']} | {r['n']} | {WORDS[r['a']]} | {r['hand'][0]:.0%}, {r['model'][0]:.0%} | {r['hand'][1]:.1f}, {r['model'][1]:.1f} | {r['was'][0]} | {r['was'][1]} |"
            for r in sorted(rows, key=lambda r: (-r["gw"], r["n"]))]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n")
    print(f"Minutes report: {len(rows)} answers; 60+ error {brier(rows, 'hand'):.3f} by hand, {brier(rows, 'model'):.3f} model; "
          f"points error {miss(rows, 'hand'):.2f} and {miss(rows, 'model'):.2f}")
    return rows


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "report":
        report(json.loads((ROOT / "site" / "data.json").read_text()), ROOT / FOLDER / "report.md")
        return
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    gh = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"], os.environ.get("GITHUB_API_URL") or "https://api.github.com")
    yes = allowed(event, gh)                                   # asked again before saving: the two jobs run minutes apart
    if what == "allowed":
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"yes={'true' if yes else 'false'}\n")
        print("Allowed" if yes else "Not ours to act on: ignored")
    elif what == "save" and yes:
        ok = save(event, gh, branch=os.environ.get("BRANCH") or "main", site=os.environ.get("SITE_URL") or "https://fpllab.co.uk/")
        sys.exit(1 if ok is None else 0)


if __name__ == "__main__":
    main()
