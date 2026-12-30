# Planner replay test (v6.62, 20 Dec 2026)

Why the planner changed, and how it was tested. Not part of the published site. Since GW17 there’s also a live record, with
plans saved before each deadline and scored afterwards: [live/README.md](live/README.md).

> **Read this first (24 Dec 2026).** Every figure from “The method” down came from replays in which
> players cost a tenth of their real price: `proj6.py` divided prices by ten twice, so money almost never held a
> squad back. The comparisons were still like for like, but the squads and moves were richer than anyone could
> afford. `proj6.py` is fixed. Use the figures in the next two sections; the older ones are kept as a record.

## What the planner’s moves delivered (30 Dec 2026, model 2026.12-f)

The newest and fairest answer to “are the planner’s transfers worth making?”. `decisions.js` replays the app’s own solver with real prices
over three seasons: 2024/25 and 2025/26 (GW2-38) and 2026/27 (GW2-16), eight squads each, 712 weekly decisions, chips off. After each
week’s moves the squad is left alone for six weeks (fewer at the end of a season) and scored on real points with auto-subs, against the
same squad with other moves, or none. Hits are taken off. `decisions_sum.py` builds the table.

| Comparison | Weeks | Projected over six weeks | Real over six weeks | Ahead | 2024/25, 2025/26, 2026/27 |
|---|---|---|---|---|---|
| The plan’s moves v no transfer | 442 | +11.0 | +8.6 ± 2.2 | 67% | +9.2, +5.8, +13.6 |
| … when it makes 1 move | 184 | +7.2 | +7.4 ± 1.4 | 71% | +9.5, +4.2, +9.3 |
| … 2 moves | 180 | +11.9 | +6.5 ± 2.4 | 62% | +4.6, +4.6, +15.5 |
| … 3 moves | 78 | +17.9 | +16.0 ± 7.4 | 69% | +15.9, +13.4, +25.8 |
| Best single move v no transfer | 658 | +5.9 | +4.6 ± 0.8 | 63% | +5.8, +2.0, +7.8 |
| Bigger set of moves v best single | 307 | +6.4 | +4.2 ± 2.6 | 58% | +2.6, +5.3, +5.9 |
| … when the solver’s gap is under 0.5 | 89 | +3.6 | +1.9 ± 2.0 | 51% | +2.8, +0.6, +2.6 |

- The plan’s moves came out ahead in all three seasons and delivered about three quarters of what was projected, more than the
  0.46 in “What moves really delivered” below. That older figure used the wrong prices, an older model and two seasons.
- When the solver has a bigger set less than 0.5 ahead of a single move, there’s nothing in it: 51% ahead, and 1.6 points behind in the
  first week (± 0.7). That’s why the planner page calls these a close call.
- In the coming week alone the plan’s moves gained +2.9 ± 0.8 (+2.5 projected).
- Letting a small move through when it pays for a better one was replayed as well and gained nothing (−26 ± 39 points), so that rule stays.

Limits: squads are left alone afterwards, which nobody does; the value of a transfer saved for later isn’t counted, which flatters bigger
sets and the plan against making no transfer; ± groups by gameweek only, though squads share players and the six-week windows overlap,
so the real error is larger; and many cuts were looked at, so no single row is a finding by itself. The results came from the v6.77 page’s solver;
one squad’s season run again with v6.78’s gave the same decisions every week.

## With real prices (24 Dec 2026)

`profiles.js` replays the app’s own solver code (cut out of `site/index.html`) with real prices each week: this
season GW4-16 (13 gameweeks), last season GW4-38 (35), 16 squads each unless noted, chips off, real points with
auto-subs. `profiles_data.py` builds its input and `profiles_sum.py` the table. ± resamples squads and gameweeks
(blocks of four weeks).

### The rules the planner already had

| Setting, against the shipped planner | This season | Last season |
|---|---|---|
| Bench order only: no 1-point bar for week one, no 2-point bar per move | +6.9 ± 10.7 | +5.9 ± 19.6 |
| Bench order and the 1-point bar | +1.0 ± 4.3 | +6.6 ± 9.6 |
| Bench order and the 2-point bar | +8.4 ± 13.5 | +15.4 ± 18.0 |
| Every sub counts 10% (no bench order) | +18.9 ± 10.7 | +12.4 ± 23.1 |

Every alternative came out a little ahead of the shipped planner on both seasons, but all within the noise except
“every sub counts 10%” this season (+18.9 ± 10.7), and that is one of four tried. So the gains the bars showed earlier
don’t hold up with real prices. They stay for now because they stop transfers nobody would make (a second keeper for £0.5m
more), not because they win points; they may cost a few. Test them again on gameweeks after GW17, which none of this
was chosen on.

### Safe, Balanced and Aggressive

Balanced goes for the most points. The other two also weigh how far a player takes you from the average team: his
points become `ep ± w × variance × (1 − 2 × EO)`, and the armband adds a further `± w × variance × (3 − 2 × EO)`,
where EO is the share of managers likely to field him, captains twice. w is `SWING_W` in the app.

| Plan, against Balanced | This season | Last season | Week-to-week spread against the average team (Balanced 12.2 / 11.3) |
|---|---|---|---|
| Safe, w 0.03 (shipped) | +5.1 ± 21.5 | +58.1 ± 26.2 | 10.2 / 10.9 |
| Safe, w 0.03, never a hit | +6.0 ± 23.1 | +51.9 ± 26.2 | 10.9 / 11.2 |
| Safe, w 0.06 | −4.1 ± 31.7 | +65.1 ± 36.9 | 9.8 / 10.9 |
| Aggressive, w 0.03 (shipped) | −9.6 ± 35.6 | −22.1 ± 33.3 | 14.1 / 12.2 |
| Aggressive, w 0.06 | −3.9 ± 55.1 | −150.0 ± 43.2 | 16.0 / 14.7 |

- The settings do what they say: Safe stays closer to the average team and Aggressive strays further.
- Neither is a way to more points. Safe’s good last season wasn’t repeated this season, so Balanced stays the default.
- w 0.06 was dropped: last season Aggressive lost 150 points with it. Stopping Safe taking hits made no clear difference.

### The average team

`average_team()` in the engine and `avgScore()` in the app: each player’s projection times the share of managers likely
to field him, from ownership and projections alone, plus 3.5 points for chips and late changes. Over 48 past gameweeks it
missed FPL’s real average by about 6.9 points a week; always guessing 50 missed by about 8. The 3.5 was fitted on
those same weeks, so expect slightly worse; `average_record()` keeps score from now on.

## The method

- `proj6.py` re-runs the engine as of every past deadline (`fit_and_project`) and saves
  six-week projections and actual points: this season GW4-14, last season GW4-38. It needs
  the lab's pickled dataset (`DS_PKL`, made from the engine's own loaders). Output
  `proj6.json` (about 5 MB) is not kept in the repository.
- `sim.js` builds 48 starting squads per season with a noisy solve, then for every week:
  solves the plan with `lp2.js` (a copy of the app's `buildLP` with switches for each idea),
  makes the week-one moves, and scores the points the team really got (auto-subs and the
  vice-captain rule included). Chips off, current prices, free transfers capped at 5.
  `node sim.js <name> '<options>' 48`; the options for every variant tried are in
  `variants.txt`. `summarise.py` compares variants team by team (same starting squad).
- Every comparison is paired: the same 48 squads, so the difference is the planner's.

## Measured from our data

- Starting keepers played 0 minutes in 2.0% of weeks this season, 5.2% last season.
- In 1,104 simulated team-weeks the backup keeper came on 2.7% of the time; the first
  outfield sub 27.2%, the second 7.7%, the third 0.5%.

## Results (points per team over the season against the old planner, ± standard error)

| Idea | This season (11 GWs) | Last season (35 GWs) | Kept? |
|---|---|---|---|
| Backup keeper counted at 3% (`bgk`) | +1.3 | −5.6 ± 4.4 | Yes, with the bench order below |
| Bench order 27% / 8% / 1% for the outfield subs (vs `bgk`) | +7.2 ± 3.0 | +7.3 ± 4.0 | Yes |
| Week one must beat saving the transfer by 1 point (`minp1`) | −1.6 ± 2.3 | +17.0 ± 5.6 | Yes |
| … by 0.5 / by 2 | 0.0 / −1.5 | −1.4 / +1.3 | No |
| Each move must add 2 points on its own, funding moves allowed, 4 rounds (vs the two above) | −0.9 | +18.6 ± 4.8 (34 better, 7 worse) | Yes |
| … 1 point / 1.5 / 3 points | 0 / −0.9 / −3.2 | +8.4 / +13.6 / +16.1 | No |
| … and stop the freed transfers being used on other small moves (`slotsmm2fc`) | −1.0 | −5.0 | No: it wastes transfers |
| A 1-point cost on every transfer (`pen1`) | +3.8 ± 2.6 | −11.0 ± 5.6 | No |
| Other solvers' weekly value of a saved transfer (`ofs`) | −1.8 | −9.9 | No |
| Never rotate keepers (vs the same settings with rotation) | | about −6 | No |

All kept together against the old planner: +4.9 ± 2.9 this season and +29.2 ± 7.2 last
season (34 of 48 teams better). This season moves less because the simulated teams rarely
piled up free transfers (1 move blocked this season, 130 last season).

## How firm these figures are (added 23 Dec 2026)

The ± above treats the 48 squads as independent, but they all live through the same
gameweeks and often own the same players. Resampling gameweeks as well as squads gives a
fairer, wider error:

| Comparison | This season | Last season |
|---|---|---|
| New planner against the old one | +4.9 (squads alone ± 2.9, with gameweeks ± 4 to 5) | +29.2 (squads alone ± 7.2, with gameweeks ± 16) |
| The 2-point bar on each move | −0.9 | +18.6 (± 4.8, ± 9) |
| The 1-point bar for week one, with the bench weights on | −2.7 | +9.0 (± 13 with gameweeks) |

About 24 variants were tried on the same two seasons, so the winner’s margin is probably
flattering. Judge the next change on gameweeks played after 23 Dec 2026, which none of these
settings were chosen on.

## The faster solver, replayed (23 Dec 2026)

The app now solves a smaller version of the same model with its own short search (`planSolve` in
`site/index.html`), in the background. The whole replay was run again with that code in place of
`lp2.js` and HiGHS’s own search (the app’s `solveData` and `readPlan` called from `sim.js`; no solve failed).

| Comparison | This season | Last season |
|---|---|---|
| Faster solver against the shipped one | 0.0 (squads ± 0.1, with gameweeks ± 0.2; 39 of 48 identical) | −4.3 (± 3.2, ± 5.8; 26 of 48 identical) |
| Faster solver against the old planner | +5.0 (± 2.9, ± 4.8) | +25.0 (± 6.4, ± 15) |

The two solvers agree to within 0.03 points on every plan compared (tests/planner.test.js with FULL=1:
52 cases, 47 with the same week-one moves). The season totals differ because near ties go another way
and each squad then takes a different path, which shows how little a few points here mean.

## Other settings replayed against the shipped ones (not adopted)

Same 48 squads per season, the shipped planner as the baseline, ± with gameweeks resampled:

| Setting | This season (11 GWs) | Last season (35 GWs) |
|---|---|---|
| Later weeks count equally (decay 1.0) | +0.4 ± 5 | −19.4 ± 14 |
| Later weeks count less (decay 0.8) | +4.3 ± 4 | −1.8 ± 9 |
| Plan 4 weeks instead of 6 | −7.1 ± 8 | −24.9 ± 16 |
| Plan 2 weeks instead of 6 | +0.3 ± 6 | −16.3 ± 22 |
| A saved transfer worth 3 instead of 1.5 | +0.6 ± 6 | +4.2 ± 15 |
| Weeks 2 to 6 count half | −0.1 ± 6 | −15.8 ± 16 |
| Never take a hit | −4.3 ± 6 | −16.1 ± 14 |
| No 1-point or 2-point bar while holding 5 free transfers (192 five-week runs starting with 5) | −0.4 ± 0.7 | +0.3 ± 0.6 |

None clearly beat the shipped settings, and decay 0.8 and a saved transfer worth 3 can’t be told
apart from them. “At most one hit” and a one-week window were not replayed. Chips are off, prices
are fixed, and squads start with 1 free transfer (except the last row, where the ± is across runs).

## What moves really delivered

Every week in the shipped replay where moves were made and at least four weeks of results
followed: 1,452 team-weeks. New squad against old squad, both held, real points and auto-subs,
before hits.

- All: 10.8 points projected, 5.0 delivered (0.46). Last season 10.9 and 6.1; this season 10.7
  and 1.5, from 8 gameweeks.
- The first week held up best (0.85); weeks two to six delivered 0.33 of what was projected.
- The weeks overlap and the squads make many of the same moves: the resampled range is about 0.27 to
  0.60. Players missing games explain part of it (last season’s buys played no minutes in 4% of first
  weeks and about 20% three to five weeks later), and well under half of it this season.
- The solver was left alone, because halving later weeks did no better (above). The plan card and
  glossary tell people to treat the gains as optimistic. (Since 30 Dec 2026 they quote the newer replay
  above.)

## Model changes put through the same replay (23 Dec 2026)

Shipped planner settings, 48 squads, same starting squads for every model, this season GW4-16
(13 GWs) and last season GW4-38 (35 GWs). ± is a 4-week block bootstrap standard error.

| Model | This season | Last season | Kept? |
|---|---|---|---|
| 2026.12-c (defenders’ DEFCON data fixed, penalties passed down FPL’s order) against 2026.12-b | −0.2 ± 5.6 | +48.9 ± 20.3 (39 better, 8 worse) | Yes |
| … plus FPL assists per expected assist by position (forwards about 1.4 to 1.5x, fitted on the other season) | −6.5 ± 4.5 | +9.9 ± 9.8 | No: the seasons disagree |

## Which plan should lead when two are close? (30 Dec 2026)

712 saved weekly decisions (three seasons, eight squads each, chips off). Each rule picked one of the
plans saved for that week, the squad was left alone, and six weeks of real points were counted, hits
taken off. Points a decision against the solver's own pick, ± with squads and gameweeks resampled:

| Rule | Different answer | Six weeks | First week only |
|---|---|---|---|
| The solver's own pick | | 0 | 0 |
| Biggest six-week total | 38% | −0.2 ± 0.6 | 0.0 ± 0.2 |
| Fewer transfers when within 0.5 points | 14% | −1.2 ± 0.5 | −0.1 ± 0.2 |
| … within 1 point | 24% | −1.5 ± 0.6 | −0.1 ± 0.2 |
| … within 2 points | 48% | −2.7 ± 0.8 | −0.5 ± 0.3 |
| Best single move every week | 68% | −1.1 ± 1.1 | 0.0 ± 0.3 |
| Biggest gain this week | 46% | +0.1 ± 0.8 | +0.6 ± 0.2 |

Nothing beat the solver's pick over six weeks, so since v6.79 the page gives that one answer and one
figure. The biggest gain this week and the biggest over six weeks pick different plans in 21% of weeks,
and neither wins when they do. Leading with a plan that has one fewer transfer, as the page does in a few cases,
changed 6% of weeks for −0.3 ± 0.3 (an approximation of the page's rule).

Limits: leaving squads alone for six weeks flatters plans with more transfers; no replayed week had
five free transfers; about 20 rules were tried on the same three seasons, so a result just outside its
range isn't a finding.

## Outside research (for context)

- open-fpl-solver (open source) counts the backup keeper at 3% and the subs at 21% / 6% /
  0.2%, values a saved transfer every week, and reports how often noisy re-runs make each
  week-one move. FPL Review (second-hand) uses 3% / 30% / 10% / 3%. A hobby project with
  a similar name found that "beat rolling by 1 point" gained about 45 points a season.
  Our own replay chose the settings above.
