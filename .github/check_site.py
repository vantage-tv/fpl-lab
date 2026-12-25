"""Look over the site folder just before it's published (used by update.yml and live.yml).

The app can't work without its page and its data, so a problem with either stops the publish and the last good site
stays up. Anything else only leaves a warning on the run: a missing extra must never hold up new data or live scores.
    python .github/check_site.py site
"""
import hashlib
import json
import sys
from pathlib import Path

site = Path(sys.argv[1] if len(sys.argv) > 1 else "site")
problems, warnings = [], []


def load(name):
    try:
        return json.loads((site / name).read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "is missing"
    except ValueError as e:
        return None, f"isn't valid JSON ({e})"


page = site / "index.html"
if not page.exists() or page.stat().st_size < 100_000 or "</html>" not in page.read_text(encoding="utf-8")[-200:]:
    problems.append("index.html is missing or cut short")
data, why = load("data.json")
if why:
    problems.append(f"data.json {why}")
elif not isinstance(data, dict) or len(data.get("players") or []) < 300 or not (data.get("meta") or {}).get("gws"):
    problems.append("data.json has too few players or no gameweeks in it")

for name, what in (("mcp.json", "the Claude and ChatGPT connector has no data"), ("status.json", "the timer can't see deadlines"),
                   ("matches.json", "players' matches and the DEFCON page have no history"),
                   ("live.json", "no live scores"), ("manifest.json", "the app can't be installed")):
    _, why = load(name)
    if why:
        warnings.append(f"{name} {why}: {what}")
if data and (data.get("meta") or {}).get("push") and load("news.json")[1]:
    warnings.append("news.json is missing or damaged: no phone notifications until the next run")
live, _ = load("live.json")
if live and live.get("gw") and not live.get("final"):  # a gameweek is on: engine/rank_sample.py makes this after the deadline
    sample, why = load("ranksample.json")
    if why or sample.get("gw") != live["gw"]:
        warnings.append(f"ranksample.json {why or 'is for another gameweek'}: no live overall rank")
status, _ = load("status.json")
if status and data and not problems:                  # the timer starts live scores from these kick-offs
    soon = str(data["meta"].get("generated"))[:10]
    known = {str(k)[:16] for k in status.get("kickoffs") or []}
    left = [m["ko"] for m in data["meta"].get("pending") or [] if m.get("ko") and m["ko"][:10] >= soon and m["ko"][:16] not in known]
    if left:
        warnings.append(f"status.json leaves out {len(left)} match{'es' if len(left) != 1 else ''} still to be played this gameweek: the timer won't start their live scores")
sw = site / "sw.js"
if not sw.exists():
    warnings.append("sw.js is missing: no offline copy")
vendor = sorted(f for f in (site / "vendor").glob("*") if f.suffix != ".txt")
if not vendor:
    warnings.append("vendor/ is missing: the planner's solver can't run")
elif sw.exists():
    mark = hashlib.sha256(b"".join(f.read_bytes() for f in vendor)).hexdigest()[:8]
    if f"fpl-lab-solver-{mark}" not in sw.read_text(encoding="utf-8"):
        warnings.append(f"the solver files changed: set SOLVER in site/sw.js to fpl-lab-solver-{mark}, or phones keep the old solver")

for w in warnings:
    print(f"::warning::{w}")
for p in problems:
    print(f"::error::{p}")
if problems:
    sys.exit(1)
print(f"Site folder looks right: data from {data['meta'].get('generated')}, {len(warnings)} warning{'' if len(warnings) == 1 else 's'}")
