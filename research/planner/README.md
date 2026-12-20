# Planner replay test (v6.62, 20 Dec 2026)

Why the planner changed, and how it was tested. Not part of the published site.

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

## Outside research (for context)

- open-fpl-solver (open source) counts the backup keeper at 3% and the subs at 21% / 6% /
  0.2%, values a saved transfer every week, and reports how often noisy re-runs make each
  week-one move. FPL Review (second-hand) uses 3% / 30% / 10% / 3%. A hobby project with
  a similar name found that "beat rolling by 1 point" gained about 45 points a season.
  Our own replay chose the settings above.
