# Does the planner win points? A live record

The replays in [../README.md](../README.md) test the planner on weeks that have already happened, and the settings were chosen on
some of those same weeks. This is the fair test: before each deadline, the site’s own planner says what a fixed set of squads
should do, that’s saved, and FPL’s points decide. The results are in [report.md](report.md). None of it is published on the site.

## What happens each gameweek

1. After a data run, `planner-record.yml` looks at the clock. In the last 13 hours before a deadline it opens this repository’s
   `site/index.html` in Chromium with the site’s live `data.json`, and asks the page’s own `solveExact` for a plan for every squad:
   the same code, small-move checks and comparison with waiting that a visitor gets.
2. It saves `gwN.json`: each team’s moves, line-up, captain, vice, bench order and hits, and the plan it was compared with.
   In the last 105 minutes it does this again each time the site has newer numbers, and the last one stands. A run that got through
   fewer plans doesn’t replace one that got through more (unless it has every Balanced plan and at least nine in ten overall),
   and nothing is saved once the deadline has passed.
3. Once FPL has checked the gameweek’s points they’re saved in `actual_gwN.json`, and `report.md` is written again. If FPL can’t
   be reached for six days after the deadline, the site’s own figures are used.
4. Next week every team starts from the squad, bank, free transfers and purchase prices its own moves left it with.

GW17’s first record was made by hand on 24 December, from that evening’s numbers, so the week counts even if the workflow isn’t
running in time. A run in the last 13 hours replaces it.

## The panel

24 made-up squads (`panel.json`), drawn once from GW17’s numbers and never changed. No real manager’s team is used. Each player’s
chance of being picked is his real ownership; a squad is kept if it costs £97.5m to £103m, has at most three players
from a club and has no more than two who won’t play that week. They start with £0.0m to £1.5m in the bank and 2, 3 or 4 free transfers.

Each squad is run as five teams that start the same:

| Team | What it does |
|---|---|
| Planner, Balanced | Follows the site’s default plan: transfers, line-up, captain and hits |
| Planner, Safe and Planner, Aggressive | The other two plans |
| Best single move | At most one free transfer a week: the affordable swap that adds most to the team’s projected points over six weeks, if any adds something. No hits, no waiting |
| Never transfers | Keeps its 15 players; best line-up and captain from the projections each week |

**Balanced against best single move is the comparison that matters**: same projections, so the gap is what the planner itself adds.

## How it’s scored

Real points with FPL’s substitutions, the vice-captain if the captain doesn’t play, and 4 off for each hit. The ± draws gameweeks
(in short runs, since one week’s squad is the next week’s too) and squads again. With under four gameweeks there’s no ±, and
the report says it’s too early until 6 to 8 are in.

## What it can’t show

- Chips are off, as in the replays, and nobody corrects minutes or overrides a plan.
- 24 squads share the same matches and many players, so they aren’t 24 separate tests. In the replays a season’s totals moved by 10
  to 20 points from luck alone, so a small edge may never be provable this way.
- If the planner or the model changes part-way, weeks before and after aren’t the same test: the report lists the versions, and each file
  has the app version, model version and a fingerprint of the solver’s code.
- If the solver runs out of time for a team, that team keeps its squad that week and the report counts it. Balanced is done first for
  every squad. A gameweek that wasn’t recorded at all is left out for everyone; the free transfer is saved.

## Running it by hand

    node research/planner/live/record.js check       is there anything to do?
    node research/planner/live/record.js score       points for finished gameweeks, then the report
    NODE_PATH=$(npm root -g) node research/planner/live/record.js record --data site/data.json --out /tmp/try

`record` needs Playwright with Chromium (`npm install --global playwright && playwright install chromium`); everything else is plain
Node. Use `--out` when trying things, so the real record isn’t touched. Tests: `node tests/planner-record.test.js`.
