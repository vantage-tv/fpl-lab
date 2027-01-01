# Does the planner win points?

Written by `record.js` after each gameweek. How it works: [README.md](README.md).

> **Too early to say anything.** Only 2 gameweeks are in, and at least 6 to 8 are needed. All the squads live through the same matches, so one player’s big week can decide everything below.

Recorded and waiting for points: GW19.

## So far: 2 gameweeks, 24 squads

Points per team in total, chips off, hits taken away. Each comparison is between teams that started with the same 15 players.

| Comparison | Points | Uncertainty | Weeks ahead |
|---|---|---|---|
| Planner, Balanced against best single move | −3.7 | too few weeks | 0 of 2 |
| Planner, Balanced against never transfers | +1.1 | too few weeks | 1 of 2 |
| Best single move against never transfers | +4.8 | too few weeks | 1 of 2 |
| Planner, Safe against Planner, Balanced | +5.7 | too few weeks | 2 of 2 |
| Planner, Aggressive against Planner, Balanced | +2.4 | too few weeks | 1 of 2 |

The one that matters is the first: both make transfers from the same projections, so the gap is what the planner itself adds. Beating a team that never transfers is much easier. The ± draws gameweeks and squads again; counting squads alone would make it look far more certain than it is.

## Week by week

Average points per team (projected in brackets).

| GW | Planner, Balanced | Planner, Safe | Planner, Aggressive | Best single move | Never transfers |
|---|---|---|---|---|---|
| 17 | 56.9 (53.8) | 59.3 (53.7) | 49.0 (53.1) | 58.9 (52.1) | 59.1 (50.6) |
| 18 | 57.5 (54.8) | 60.8 (55.0) | 67.8 (54.1) | 59.2 (53.7) | 54.1 (51.4) |

| GW | Balanced: transfers, hits | Simple: transfers | Balanced captains | Captain’s points: Balanced, never transfers |
|---|---|---|---|---|
| 17 | 67, 4 | 24 | Haaland 20, B.Fernandes 3, Wirtz 1 | 10.8, 10.7 |
| 18 | 15, 1 | 24 | Haaland 21, B.Fernandes 2, Gabriel 1 | 2.5, 2.3 |

## That week’s decision on its own

- When it made moves, against keeping the same squad that week (hits taken away): −1.9 a team, from 33 decisions in 2 gameweeks.
- When it saved the transfer, against making the moves it turned down: −1.7 a team, from 15 decisions in 1 gameweek.

Only the first week counts here, and most of a transfer’s value comes later, so expect small numbers either way.

## What moves were meant to add, and what they did

Balanced plan, new squad against old squad, both kept, before hits. In the replays about half of the projected gain turned up.

- First week: 3.3 projected, −1.3 delivered (33 team-weeks).

## Versions

If the planner or the model changes part-way, the weeks before and after aren’t the same test.

- From GW17: app 6.75, model 2026.12-d, solver 8d6f069d

