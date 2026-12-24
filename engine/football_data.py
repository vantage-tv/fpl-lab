"""The only code in the project that downloads from football-data.co.uk, and what keeps it polite.

Its owner allows private use and "at most light (twice per week maximum) automated download". So:
- At most two download occasions in any rolling 7 days, for the whole project. An occasion fetches each file it needs
  once: no retries. A failed download still counts.
- The count is research/football-data/log.json on the main branch. A slot is claimed by pushing a new line to it BEFORE
  anything is downloaded, on top of the newest copy of the branch. GitHub accepts only one of two pushes made on the same
  copy, so two runs can never both take a slot, and a run that dies later has still been counted.
- If the log is missing, damaged or can't be reached, nothing is downloaded. Nothing here can create a log.
- Outside GitHub Actions on the main branch it does nothing: a developer's machine never downloads.

When: Friday from 16:00 UTC (weekend odds and referees), and Tuesday from 15:00 UTC if there's a midweek deadline. Only
if a deadline is close, and the limit comes first: a run at the wrong moment simply goes without.

What's kept, in research/football-data/derived.json: referees, cards and fouls per match, and the goals and result chances
the odds imply. Never their files or prices: this repository is public. The engine reads that file (fpl_engine.fd_store).

Run before the engine: python engine/football_data.py
"""
import io
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fpl_engine as E  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "research/football-data"
LOG, STORE = f"{FOLDER}/log.json", f"{FOLDER}/derived.json"
FIXTURES = "https://www.football-data.co.uk/fixtures.csv"
BRANCH = "main"
MAX_CLAIMS = 2
WEEK = timedelta(days=7, minutes=5)      # a few minutes over, in case two machines' clocks differ
KEEP_CLAIMS = 60                         # lines of the log to keep: far more than the count needs
SEASON_MATCHES = 380
LAST_SEASON_TRIES = 3
UA = {"User-Agent": "fpl-lab (hobby project, twice a week at most)"}


def utc(text):
    t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("a time without a time zone")
    return t


def stamp(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- the limit
def allowed(log, now):
    """(True or False, why). log is the parsed log.json. Anything odd about it means no."""
    try:
        claims = [utc(c["at"]) for c in log["claims"]]
        start = utc(log["not_before"]) if log.get("not_before") else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return False, "the download log is missing or unreadable"
    if start and now < start:
        return False, f"no downloads before {stamp(start)}"
    recent = [t for t in claims if t > now - WEEK]            # a claim dated in the future counts too
    if len(recent) >= MAX_CLAIMS:
        return False, f"{len(recent)} downloads in the last 7 days already; the next is possible from {stamp(sorted(recent)[-MAX_CLAIMS] + WEEK)}"
    if any(t > now - timedelta(hours=24) for t in recent):
        return False, "already downloaded within the last day"
    return True, f"{len(recent)} of {MAX_CLAIMS} used in the last 7 days"


def window(now):
    """The part of the week worth a download, or None. The deadline check comes after (worth_it)."""
    day, hour = now.weekday(), now.hour
    if (day == 4 and hour >= 16) or (day == 5 and hour < 11):
        return "weekend"
    if (day == 1 and hour >= 15) or (day == 2 and hour < 12):
        return "midweek"
    return None


def worth_it(slot, deadlines, now):
    """Is there a deadline this download would help? deadlines: times (UTC)."""
    ahead = sorted(d for d in deadlines if d > now)
    if not ahead:
        return False
    if slot == "midweek":                                     # Tuesday to Thursday; Friday's download serves anything later
        return ahead[0] - now <= timedelta(hours=60) and ahead[0].weekday() in (1, 2, 3)
    return ahead[0] - now <= timedelta(hours=72)


# ---------------------------------------------------------------- git: the shared count
def git(root, *args, data=None, env=None):
    who = {f"GIT_{x}_{k}": v for x in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "fpl-lab-bot"), ("EMAIL", "actions@users.noreply.github.com"))}
    r = subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, text=True, timeout=90,
                       env={**os.environ, **who, "GIT_TERMINAL_PROMPT": "0", **(env or {})})
    if r.returncode:
        raise RuntimeError(f"git {args[0]}: {r.stderr.strip()[-200:]}")
    return r.stdout.strip()


def tip(root):
    """The newest commit on the main branch, fetched now."""
    git(root, "fetch", "--quiet", "origin", BRANCH)
    return git(root, "rev-parse", "FETCH_HEAD")


def read_at(root, commit, path):
    try:
        return json.loads(git(root, "show", f"{commit}:{path}"))
    except (RuntimeError, ValueError):
        return None


def push_file(root, parent, path, text, message):
    """Commit one file on top of `parent` and push it, without touching the working folder. Fails if the branch has
    moved on since `parent`, which is what makes a claim safe."""
    with tempfile.TemporaryDirectory() as d:
        env = {"GIT_INDEX_FILE": str(Path(d, "index"))}
        git(root, "read-tree", parent, env=env)
        blob = git(root, "hash-object", "-w", "--stdin", data=text)
        git(root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
        commit = git(root, "commit-tree", git(root, "write-tree", env=env), "-p", parent, "-m", message)
    git(root, "push", "--quiet", "origin", f"{commit}:refs/heads/{BRANCH}")
    return commit


def claim(root, now, slot, tries=4):
    """Take a download slot. True only once GitHub has accepted the new line in the log."""
    for n in range(tries):
        try:
            head = tip(root)
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            print("football-data.co.uk: the download log can't be reached, so no download:", e)
            return False
        log = read_at(root, head, LOG)
        ok, why = allowed(log, now)
        if not ok:
            print(f"football-data.co.uk: no download, {why}")
            return False
        log["claims"] = (log["claims"] + [dict(at=stamp(now), slot=slot, run=os.environ.get("GITHUB_RUN_ID"))])[-KEEP_CLAIMS:]
        try:
            push_file(root, head, LOG, json.dumps(log, indent=1) + "\n", "Count a football-data.co.uk download")
            print(f"football-data.co.uk: download slot taken ({why} before this one)")
            return True
        except subprocess.TimeoutExpired:
            print("football-data.co.uk: no answer to the claim, so no download")      # it may have been counted: never assume not
            return False
        except RuntimeError as e:
            print(f"football-data.co.uk: claim not accepted (try {n + 1}):", e)        # someone else pushed first: look at the log again
    return False


# ---------------------------------------------------------------- the download
def get_csv(url):
    """One request, no retries."""
    import requests
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    try:
        text = r.content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = r.content.decode("latin-1")
    return pd.read_csv(io.StringIO(text), on_bad_lines="skip")


def refresh(store, now, get=get_csv):
    """Fetch what's needed once each and return the updated store. A file that fails, or comes back shorter than what we
    have, leaves the saved figures alone. Last season's file is fetched only until all of it has been saved."""
    store = dict(store or {})
    seasons = {s: v for s, v in (store.get("seasons") or {}).items() if s in (E.SEASON, E.PREV_SEASON)}
    last = seasons.get(E.PREV_SEASON) or {}
    want = [("coming", FIXTURES), (E.SEASON, E.FD_SEASON.format(code=E.season_code(E.SEASON)))]
    if len(last.get("rows") or []) < SEASON_MATCHES and last.get("tries", 0) < LAST_SEASON_TRIES:
        want.append((E.PREV_SEASON, E.FD_SEASON.format(code=E.season_code(E.PREV_SEASON))))
        seasons[E.PREV_SEASON] = dict(last, tries=last.get("tries", 0) + 1)
    done = {}
    for name, url in want:
        try:
            df = get(url)
            rows = E.fd_coming_rows(df) if name == "coming" else E.fd_season_rows(df)
        except Exception as e:  # noqa: BLE001 - whatever went wrong, the slot is spent and the old figures stay
            done[name] = f"failed ({type(e).__name__}: {e})"[:120]
            continue
        old = (store.get("coming") if name == "coming" else seasons.get(name)) or {}
        if name == "coming":
            if not rows:
                done[name] = "no Premier League matches in it, so the saved ones stay"
                continue
            store["coming"] = dict(fetched=stamp(now), rows=rows)
        elif len(rows) < max(1, len(old.get("rows") or [])):
            done[name] = f"only {len(rows)} matches, so the saved {len(old.get('rows') or [])} stay"
            continue
        else:
            seasons[name] = dict(old, fetched=stamp(now), rows=rows)
        done[name] = f"{len(rows)} matches"
    store.update(seasons=seasons, last_download=dict(at=stamp(now), files=done))
    print("football-data.co.uk:", "; ".join(f"{k}: {v}" for k, v in done.items()))
    return store


def dump(store):
    """One match to a line, so the saved changes stay small."""
    lines = lambda rows: "[\n" + ",\n".join("   " + json.dumps(r, separators=(",", ":"), ensure_ascii=False) for r in rows) + "\n  ]"
    def block(v):
        if isinstance(v, dict) and isinstance(v.get("rows"), list):
            head = {k: x for k, x in v.items() if k != "rows"}
            return "{" + "".join(f"{json.dumps(k)}: {json.dumps(x)}, " for k, x in head.items()) + '"rows": ' + (lines(v["rows"]) if v["rows"] else "[]") + "}"
        if isinstance(v, dict):
            return "{" + ", ".join(f"{json.dumps(k)}: {block(x)}" for k, x in v.items()) + "}"
        return json.dumps(v, ensure_ascii=False)
    return "{\n" + ",\n".join(f" {json.dumps(k)}: {block(v)}" for k, v in store.items()) + "\n}\n"


def coming_deadlines():
    boot = E.fpl_session().get(f"{E.API}/bootstrap-static/", timeout=20).json()
    return [utc(e["deadline_time"]) for e in boot["events"] if e.get("deadline_time")]


def main(root=ROOT, now=None, get=get_csv, deadlines=coming_deadlines):
    now = now or datetime.now(timezone.utc)
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("GITHUB_REF_NAME") != BRANCH:
        print("football-data.co.uk: only the scheduled runs on GitHub download; using the saved figures")
        return False
    slot = window(now)
    if not slot:
        print("football-data.co.uk: not a download time; using the saved figures")
        return False
    if not allowed(read_at(root, tip(root), LOG), now)[0]:     # the cheap check first; claim() makes the one that counts
        print("football-data.co.uk: no download,", allowed(read_at(root, "FETCH_HEAD", LOG), now)[1])
        return False
    if not worth_it(slot, deadlines(), now):
        print("football-data.co.uk: no deadline close enough to need a download")
        return False
    if not claim(root, now, slot):
        return False
    store = refresh(read_at(root, "FETCH_HEAD", STORE) or E.fd_store(Path(root, STORE)), now, get)
    text = dump(store)
    Path(root, STORE).write_text(text)
    for _ in range(3):                                         # saved at once, so a run that fails later doesn't lose it
        try:
            push_file(root, tip(root), STORE, text, "Save figures from football-data.co.uk")
            break
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            print("football-data.co.uk: figures not pushed yet:", e)
    return True


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001 - the engine has the saved figures: never stop the run
        print(f"football-data.co.uk step failed: {type(e).__name__}: {e}", file=sys.stderr)
