# Older seasons: do they improve the forecasts? (1 Jan 2027)

Source: github.com/vaastav/Fantasy-Premier-League (MIT; credited on the About page). Its files have no weekly injury flags, but its git
history does: `players_raw.csv` was saved after nearly every gameweek from 2018/19. That gives six more seasons (2018/19 to 2023/24),
90,021 usable player-weeks beside our 43,242. Each file was matched to its gameweek by season minutes, and none is later than the deadline it is
used for. Rebuilt 2024/25 against our own copy: minutes the same 100%, flags 97%.

The bar: better on 2024/25, 2025/26 and 2026/27 (to GW16), settings chosen without the season being scored. Players owned by 1%+, Brier x1000
for playing an hour, minus = better, standard error in brackets. Each result was re-checked separately.

| Idea | Chance of an hour | Points, squared error | Verdict |
|---|---|---|---|
| Add the old rows to the shipped minutes model | +0.2 (0.2) | not run | No. Rows from 2022 on: level |
| Injured and doubtful players, weeks 2 to 6, version D | -1.04 (0.19) | -0.022 (0.005) | Yes, build. Better in all three seasons |
| Same, version C (keeps the normal fade) | -1.37 (0.20) | -0.028 (0.005) | Better score, but marks down flagged players only |
| Average with boosted trees | -1.38 (0.27) | -0.006 (0.005) | Better minutes, no proven points, adds a tree model |
| Past seasons' start share | -0.59 (0.21) | -0.005 (0.004) | Better minutes, no proven points; last season gives most of it |

What the engine gets wrong in `availability()`, weeks 2 to 6, as a share of his normal chance of an hour:

- "Unknown return date": the engine says 25/50/75/100/100%. It was 17/32/46/57/66%.
- Dated injuries: the engine says 0% before FPL's date and 85% from it. It was 9% at 8+ days before, 31% in the last week before, 55% on days 0 to 3,
  70% on days 4 to 7, 89% on days 8 to 14, then 100%.

Version D divides out the fade fit players show too (96/93/90/88/87%), which fits USE_AVAIL_DECAY = False. Before shipping: use about 15-25% for the last
week before the date (recent seasons 13-23%; old flags are staler), make sure a 75% doubt is never below a 50% one, run the planner replay, and give
last season's backtest its own table (`later_tables.json`).

**Shipped in v6.83 (model 2027.01-b)**: version D with rounded figures, 20% in the last fortnight before a date, 0 before that, doubts in order, and the shares
after week six measured too (`ext.py`: 82, 92, then 100%). Against the live model, same inputs, settings without the season scored: squared error, weeks 2 to 6,
owned by 1%+, -0.0229 (0.0046), better in 66 of 86 weeks and all three seasons (-0.023, -0.020, -0.030); average miss -0.0035 (0.0012); the coming week the same apart
from a few players. Someone still listed as injured once FPL's date has come now counts 30% for the next match (85% before): over nine seasons it was 41% of his normal chance of an hour (753 cases), in the
last three 8% (81 cases). The 20% and 30% are judgement between the two, so those two did see the scored seasons.

Also found:

- Back from injury, starting price, no minutes yet and the crowd layer all hold up on six seasons they never saw. The "rested" size holds too once the fault
  below is removed.
- Fault: `rested_last` counts two matches in the same gameweek as a rest. His record already shows 90 minutes, so the input lifts someone who should
  go down. 11 recent rows, 230 old. Matters only after double gameweeks.
- Don't fit ownership or buying on these old seasons as `build.py` stands: managers are undercounted in blank gameweeks, and buying runs right up to the deadline.

The scripts are a record. They expect the repo's raw files and our earlier working files beside them, which aren't kept here.
