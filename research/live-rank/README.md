# Can we work out live overall rank ourselves? Test on GW16 (25 Dec 2026)

**Yes, from about 2,000 managers' teams.** Typical error: 4% at rank 1,000, 3% at 10,000, 2% at 100,000, 1.5% at 500,000 and under 1% below 5 million.
**But check FPL's own numbers first.** The Premier League says overall and league ranks update live during matches this season. If the public pages show that,
reading the rank is simpler and exact. `probe_live.py` answers it in one match (first chance 26 Dec, 12:30). The sample is then needed only for
auto-subs before FPL applies them, ownership near your rank, what moved your rank, and as a fallback.

## Typical error / error beaten 9 times in 10, % of rank (GW16, 150 redraws; 37 at 5,000)
| Managers | 1k | 10k | 50k | 100k | 500k | 1m | 3m | 6m | 9m |
|---|---|---|---|---|---|---|---|---|---|
| 250 | 11/26 | 7/18 | 5/13 | 5/12 | 4/10 | 4/9 | 4/8 | 2/4 | 1/2 |
| 500 | 7/19 | 5/12 | 4/8 | 4/8 | 3/7 | 3/7 | 2/6 | 1/3 | 1/2 |
| 1,000 | 6/13 | 4/9 | 3/7 | 3/7 | 2/4 | 2/4 | 2/4 | 1/2 | 0.5/1 |
| 2,000 | 4/10 | 3/7 | 2/5 | 2/5 | 1.5/4 | 1.4/4 | 1.2/3 | 0.7/2 | 0.4/1 |
| 5,000 | 3/7 | 2/5 | 1.4/4 | 1.4/3 | 1.4/3 | 1.1/3 | 1.2/2 | 0.5/1 | 0.3/0.6 |
| Take off the average score | 92 | 85 | 75 | 70 | 48 | 38 | 14 | 1 | 3 |
| Take off the average near you (2,000) | 36 | 26 | 18 | 15 | 10 | 10 | 12 | 1 | 2 |
| Plain weighted count (2,000) | 7/16 | 5/11 | 4/11 | 5/11 | 4/10 | 5/10 | 4/9 | 4/9 | 4/9 |

The one sample whose teams were really read (1,833) was unlucky at 10,000: 10% too good there, 0 to 4% elsewhere.
Other weeks (GW9-16, histories, about 1,800 managers not chosen for those weeks, so a harder test): 9/27 under 3k, 5/13 at 3k-30k, 3/8 at 30k-300k, 2/5 at 300k-2m,
2/4 at 2m-6m, 0.4/0.9 below.

## Method
1. `collect.py pages`: overall-league pages give the points total at every rank. Pages work to 99,999 (rank 5m) through our relay; below that, random entry IDs (1 to 11.48m).
2. `pool.py`: `thin()` draws the sample by rank BEFORE the gameweek. Selecting by the final table and not correcting for it gives errors of 30-60% inside the top 300k (seen in `weeks.py`, "spread" row).
3. `score.py`: scores each team; exact for 1,833 of 1,833 (GW16) and 1,830 of 1,830 (GW15).
4. `est.py` `spread()`: the old totals of all 11.4m are known, so the sample only says how gameweek points are spread near each rank. Output: one table, points total -> rank.
5. `stage.py`: hour by hour, auto-subs, effective ownership, what moved your rank. `sim.py`: the table above. `ties.py`: ties go to fewer transfers (99.4% of 11,225 pairs).

## Costs
About 200 league pages (any time between gameweeks) + 2,000 picks once after the deadline = 2,200 reads; 1,833 picks took 228 s at 8 a second. During matches: 2 FPL pages a refresh,
whatever the number of visitors; scoring 2,000 teams 0.02 s, the rank table 0.1 s.

## Not tested
A gameweek in progress; provisional bonus; reading 2,200 pages from GitHub Actions; pages past 99,999; how soon picks open after a deadline. One gameweek for the main table.
Data files hold entry ids and numbers only.
