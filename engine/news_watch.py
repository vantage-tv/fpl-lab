"""Does team news from the papers beat FPL's own flags? Collected before each deadline and scored afterwards (research only:
nothing here moves a projection).

1. research/news/gwN.json: Touchline Wire's injury list (touchlinewire.com, free with a credit and a link; ours is on the
   About page) is FPL's own list, but for some players it adds a chance of playing that an AI worked out from a news article.
   Only those players are saved: their chance, FPL's at the same moment and the site the article was on. One request a run,
   only in the last 48 hours before a deadline; the last one before it stands.
2. research/news/report.md: once a gameweek is over, whose chance was nearer to who started: theirs, FPL's or ours. What
   matters is the players where theirs and FPL's differ.

The list's other field called "news" is FPL's own line, so it is ignored: scoring it would score FPL against itself. Quotes,
summaries and article addresses are never saved or printed: this repository and its logs are public, and the words belong to
whoever wrote them. First looked at on 1 Jan 2027: 107 players listed, 6 with an article, 3 of them different from FPL. It
only covers players FPL has flagged, so it says nothing about a fit player who might be rested.
"""
import json
import re
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flag_watch as W  # noqa: E402

NEWS = W.ROOT / "research" / "news"
THEIRS = "https://touchlinewire.com/api/v1/injuries"
WITHIN = timedelta(hours=48)
ENOUGH = 100                                                   # players where the two differ, before it's worth acting on
RULED_OUT = ("i", "s", "n", "u")


def percent(v):
    """0 to 1 from a percentage, or None if it isn't one."""
    return round(v / 100, 3) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100 else None


def site(link):
    """The name of the site an article is on, and nothing else of the address."""
    try:
        host = urlsplit(link).hostname if isinstance(link, str) else None
    except ValueError:
        return None
    return re.sub(r"^www\.", "", host)[:60] if host and re.fullmatch(r"[a-z0-9.-]+", host) else None


def fpl_chance(e):
    """FPL's own chance that a player can play, 0 to 1."""
    c = percent(e.get("chance_of_playing_next_round"))
    return c if c is not None else 0.0 if e.get("status") in RULED_OUT else 1.0


def fetch_theirs():
    import requests
    r = requests.get(THEIRS, headers=W.UA, timeout=40)
    r.raise_for_status()
    return r.json()


def save_news(D, boot, now=W.clock, get=fetch_theirs, folder=NEWS):
    gw, dl = W.coming(D, boot)
    if not dl or not dl - WITHIN <= now() < dl:
        print(f"News: only asked for in the {WITHIN.total_seconds() / 3600:.0f} hours before a deadline")
        return None
    if not boot:
        print("News: FPL didn't answer, so there is nothing to compare with. Not asked for")
        return None
    reply = get()
    if now() >= dl:
        print("News: the deadline passed while waiting, nothing saved")
        return None
    listed = [x for x in (reply.get("data") if isinstance(reply, dict) else None) or [] if isinstance(x, dict)]
    if not listed:
        print("News: no players in the reply. Its fields:", W.outline(reply)[:600])
        return None
    fpl, find, notes, odd = {e["id"]: e for e in boot["elements"]}, W.club_finder(D), {}, 0
    for x in listed:
        about = x.get("gemini_intel")
        if not isinstance(about, dict):
            continue
        # their number for him is FPL's; the club and name have to agree before it's trusted
        pid, chance, where = x.get("player_id"), percent(about.get("likelihood")), site(about.get("link"))
        e = fpl.get(pid) if isinstance(pid, int) else None
        if not e or chance is None or not where or find(x.get("team")) != e["team"] or W.fold(x.get("web_name") or "") != W.fold(e["web_name"]):
            odd += 1
            continue
        notes[str(pid)] = dict(club=e["team"], theirs=chance, fpl=fpl_chance(e), site=where)
    W.save(folder / f"gw{gw}.json", dict(gw=gw, deadline=W.stamp(dl), saved=W.stamp(now()), source="Touchline Wire, https://touchlinewire.com", listed=len(listed), notes=notes))
    print(f"News: GW{gw} saved. {len(listed)} players listed, {len(notes)} with an article behind them, {sum(n['theirs'] != n['fpl'] for n in notes.values())} different from FPL, {odd} left out as unclear")
    return notes


# ---------------------------------------------------------------- afterwards
def rows_for(news, flags, started):
    """[their chance, FPL's, ours, started] for everyone whose club played exactly once that gameweek."""
    return [[n["theirs"], n["fpl"], (flags["starters"].get(pid) or [0, 0, 0.0])[2], int(int(pid) in started[str(n["club"])])]
            for pid, n in news["notes"].items() if str(n["club"]) in started]


def report(D=None, boot=None, folder=NEWS, flags=W.FLAGS, lineups=W.LINEUPS, now=W.clock):
    started, rows, weeks = W.load(lineups / "started.json") or {}, [], 0
    for f in sorted(folder.glob("gw*.json"), key=lambda p: int(p.stem[2:])):
        n, fl = W.load(f), W.load(flags / f.name)
        if not n or not fl or str(n["gw"]) not in started or W.utc(n["saved"]) >= W.utc(n["deadline"]):
            continue
        rows += rows_for(n, fl, started[str(n["gw"])])
        weeks += 1
    if not weeks:
        print("News: no finished gameweeks to score yet")
        return None
    def table(rs):
        if not rs:
            return "None yet."
        said = lambda i: f"{sum(r[i] for r in rs) / len(rs):.0%}"
        off = lambda i: f"{sum((r[i] - r[3]) ** 2 for r in rs) / len(rs):.3f}"
        return (f"{len(rs)} players, {sum(r[3] for r in rs) / len(rs):.0%} of them started.\n\n| | Said, on average | Error (lower is better) |\n|---|---|---|\n"
                f"| Touchline Wire | {said(0)} | {off(0)} |\n| FPL | {said(1)} | {off(1)} |\n| Ours | {said(2)} | {off(2)} |")
    differ = [r for r in rows if r[0] != r[1]]
    text = ["# Does team news from the papers beat FPL’s flags?\n",
            f"Updated {now():%d %b %Y}. {weeks} gameweek{'s' if weeks != 1 else ''}, saved before each deadline. Nothing here moves a projection.\n",
            f"## Where it differed from FPL ({len(differ)} of about {ENOUGH} needed)\n\n{table(differ)}\n",
            f"## Everyone with an article\n\n{table(rows)}\n",
            "Error is the average squared gap between the chance given and whether he started. Theirs and FPL’s are chances of playing, ours is for 60 minutes or more, "
            "so a fit player left on the bench counts against them more than us: compare theirs with FPL’s first.\n",
            "Team news: [Touchline Wire](https://touchlinewire.com)."]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.md").write_text("\n".join(text) + "\n")
    print(f"News report: {weeks} gameweeks, {len(rows)} players scored, {len(differ)} where it differed from FPL")
    return rows


def main():
    D = json.loads(W.DATA.read_text())
    try:
        boot = W.fpl("bootstrap-static/")
    except Exception as e:  # noqa: BLE001
        print(f"News: FPL didn't answer ({type(e).__name__})")
        boot = None
    for step in (save_news, report):
        try:
            step(D, boot)
        except Exception as e:  # noqa: BLE001 - research only, and never print what the reply held
            print(f"{step.__name__} failed: {type(e).__name__}", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"News watch failed: {type(e).__name__}", file=sys.stderr)
