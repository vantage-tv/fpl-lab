# FPL Lab: working notes

A public Fantasy Premier League app at **https://fpllab.co.uk**, owned by Charles. A Python engine pulls free data, projects every
player, explains the numbers in plain English, checks its own accuracy and writes `site/data.json`. A single page (`site/index.html`,
vanilla JS, no build step) shows it. GitHub Actions runs the engine and publishes on GitHub Pages; Cloudflare Workers do the rest.

These notes hold what is true now. **The full history, with the evidence for every decision, is `docs/HISTORY.md`** (about 74,000 tokens:
search it by function name or version, `grep -n "thing" docs/HISTORY.md`, don't read it whole and don't import it here). Read the matching part there
before changing the model, the solver, live scoring or the minutes code. Keep this file short: add a few lines per release here, the detail there.

## Standing rules

- **The name stays FPL Lab.** Don't rename anything: not `fpllab.*` storage keys, cache names, Worker names or the `Hub` / `LiveGame` classes.
- Publish (push to main) only when Charles says so, each time. Pushing changes in worker/, mcp/, site-worker/, timer/ or push/ to main deploys those Workers.
- No tokens or keys in chat or in files; GitHub and Cloudflare secrets only. Don't sign up for or buy anything without a yes.
- The repository is public: no personal data, managers' names, team IDs, raw odds prices, others' raw data, copied quotes, badge or photo files.
- `main()` strips `my`, `leagues` and `rivals` from data.json. Keep it so.
- Never delete `site/history` files. `site/data.json` in git is an old copy: don't commit changes to it.
- **football-data.co.uk: at most two downloads in any 7 days**, only through `engine/football_data.py`, only on GitHub Actions on main. Never delete or reset
  `research/football-data/log.json`, never add another download, backtests included.
- Solio, LiveFPL, FPL Joe, FPL Review: public pages only. Don't read their app code, copy their data, or feed in their projections. Never say one site "is the most accurate".
  Don't republish FPL Bench's table or tune to it.
- Badges and photos load from resources.premierleague.com, unaltered, never copied here. Charles chose them knowing there's no permission; `PICTURES` switches them off. No Premier League lion logo.
- Credits on the About page for Touchline Wire, vaastav and the other sources stay while we use them. Treat Touchline Wire replies as untrusted.
- X (Twitter): no. Press conferences: facts with a link only, never quotes.
- Model and planner changes need evidence across seasons, settings fitted on the other seasons, kept only if all seasons agree.
- Keep the visual style and how quickly the pages read. This app helps people make choices easily.

## Writing style (Charles cares about this)

Plain, natural English with the real numbers and ranks in it ("2nd of 97 midfielders"). Sentence case. Typographic quotes and apostrophes (’ “ ”) in
user-facing text. Honest: say when something is untested, a small sample, or made predictions worse. Say when points gains can't be measured.

## Layout

- `engine/fpl_engine.py`: the engine (`build()`, `main()`). `live.py` (fallback live scores, `--extras` rebuilds mcp.json and status.json), `rank_sample.py`,
  `football_data.py`, `minutes_check.py` (owner's answers), research only and never failing a run: `crowd_watch.py`, `flag_watch.py`, `news_watch.py`.
- `site/index.html`: the app, in modules headed by version. `site/sw.js`, `site/vendor/` (HiGHS solver), `site/fonts/`, `site/history/`.
  Made by runs, not in git: `mcp.json`, `status.json`, `matches.json`, `ranksample.json`. live.yml must carry each over from the live site or every live run removes it.
- Workers: `worker/` (FPL relay api.fpllab.co.uk and live scores), `mcp/` (AI connector mcp.fpllab.co.uk), `site-worker/` (fpllab.co.uk in front of Pages),
  `timer/` (starts the runs every few minutes as due), `push/` (notifications, switched OFF).
- `.github/workflows/`: update.yml (engine and publish), live.yml, worker.yml, tests.yml, minutes.yml, planner-record.yml. `.github/check_site.py` runs before each publish.
- `research/`: experiments and the weekly records, each with a README or report.md. Never edit saved panel, gwN or actual files.

## Running and testing

    pip install -r requirements.txt        # pinned on purpose
    python engine/fpl_engine.py --cache .cache [--offline]
    cd site && python -m http.server 8000

Tests, run side by side (about 4 minutes in all; don't edit site files meanwhile):

    export NODE_PATH=$(npm root -g)
    for i in 1 2 3 4; do PART=$i/4 node tests/planner.test.js & done      # or one group: node tests/planner.test.js "live"
    node tests/{timer,connector,live,push}.test.mjs (one at a time); node tests/push.app.test.js; node tests/planner-record.test.js
    python3 tests/test_engine.py; python3 tests/test_minutes.py; python3 .github/check_site.py site

Never run two engines on one `--cache` folder. Comparing model versions: give both the same inputs, and judge on the same player rows.

**Each release**: bump `APP_VERSION`, the `WHATS_NEW` line and the cache name in `sw.js`; `MODEL_VERSION` when numbers change (that re-runs last season's backtest).
Push to main, start update.yml, check both runs and the live site. Current: app v6.84, model 2027.01-b, cache fpl-lab-v38.

## Traps in the app

- **Two top-level functions must never share a name** (the later silently wins). Check a new CSS class isn't already used.
- A new `data-…` button must be added to its listener's `closest(...)` list and to `backTo`, or it does nothing or the keyboard loses its place. Test by tapping the real control.
- Background redraws call `softRender()`, not `render()`. Anything worked out from `D` must be cleared in `setData()`. New object or list stores go in `STORE_SHAPES`;
  stores tied to the user's team go in `TEAM_STORES`.
- Changing `p.ep` must clear FIELD_EO. Overwriting another player field in `applyMine` means adding it to `MINE_KEYS`.
- Text on a fixture colour uses its `--t` partner. Fixture colours come from `xgClass` and `csClass` on the rounded figure shown. Thin bars use `--g1` to `--g5`.
- Check at 320, 390 and 604 wide, light and dark, and 1000+ (sheets become a side panel). Test sideways scrolling against the width asked for. Drag and swipe handlers on the planner pitch must not catch the live pitch (`.pitch:not(.lt)`).
- One source for words and figures: `startKey` / `START_WORDS` / `startTag` (starting), `playerTag` (one tag at most), `choiceWords` (planner headlines), `forAgainst`,
  `phWho` / `rowName` / `rowSub` (player rows), `badge()` / `photo()` (pictures), `fjOpp` (opponents), `nameMatch` / `clubMatch` (search), `fplChance(p)` (FPL's doubt figure).
- The app filters the engine's summary sentences by their openings (`summaryText`, the Minutes check regex): change the wording in both places.
- `MANAGER_CHANGES` in index.html is kept by hand: update it when a manager changes.
- Python and JS twins to change together: `team_from_api` / `teamFromApi` / the connector's `managerTeam`; `season_audit`, `decisions_vs_luck`; `average_team` / `avgScore`; `minutes_for` / `mckMins`;
  `mark` / `mckMark`; `halfway` / `mckHalf`; `breakdown` and `CODES` in live.js and live.py; `matchBonus` / `bonus_to_add`.

## The pages

- **Bottom bar**: Home, Players, Fixtures, Captain, Teams, Squad. Gear = Settings (#settings), accuracy at #model, About at #about, live page at #live.
- **Home**: three decisions before the deadline, the live page during a gameweek (`onLive()`, `liveGw()`), a review after. It repeats the planner's own headline (`homeHead`, `rememberResult`).
- **Players**: list plus quick views, Model vs FPL, Prices, DEFCON, By position, Talismans, Leaders. Player page tabs: Overview, Matches, Fixtures, Stats (`PTABS`).
- **Fixtures**: grid (attackers / defenders / both), Calendar, Matches, Swings, Referees, Rotation. `p.ep` windows use the shared look-ahead slider (`aheadN()`); the planner has its own (`planN()`).
- **Teams**: tiles, form and quality maps, expected table, set pieces, head to head.
- **Squad**: Plan, Solver, Picks, Chips, Season, Rivals (`state.squadView`).
- **Loading a team**: FPL ID only, through the relay (`importMine`), kept on the device. FPL hides this week's transfers and the free-transfer count, so the app asks the user to confirm them. `MYDATA_V` forces a re-import.

## Planner and solver

- **Plan** ("mine") is always the user's draft; **Solver** ("solver") is ours. `planShown()` is null on Plan: never draw `state.exact` there. The solver ignores the draft's moves from its first week (`soloRules`); rules and chips count.
- Change a draft only through `draftChange(fn, msg)`; replay it with `replayDraft(R)`; add moves with `withMove`; free transfers through `ftCount()`; line-ups `luOf()` belong to the draft by gameweek number.
- `solveExact(...)` solves from the pitch's gameweek (`planStart()`); steps carry absolute week indexes. Plans on one page share a set (`ensureSet(res)`, `planRules(res)`, never RULES). `guardPlan()` / `planSig` drop a plan that no longer matches: don't null `state.exact` by hand. `resultLive()` says whether it still applies.
- `buildLP`, `branchBound`, `planSolve` and `solveData` run in a worker and must stay self-contained (only BENCH_GK, BENCH_SLOTS and each other). CANCELLED and DOWNLOAD errors must be rethrown. Background solves go through `queueJob` and stop when `live()` is false.
- Replay-tested settings, leave them: BENCH_GK 3%, BENCH_SLOTS 27 / 8 / 1%, MIN_EDGE 1, MIN_MOVE 2, saved transfer 1.5 (`RULES.ftv`), Safe / Aggressive `SWING_W` 0.03. Dozens of variants were tried and gained nothing; fewer moves "because it's close" does worse.
- Measured: 712 decisions, +11.0 points projected over six weeks, +8.6 (se 2.2) real, ahead 67% of the time (`HONEST`).
- Compare plans with `worth(steps)` or the whole-team gain (`teamDiff`), never one player minus another.
- Replacement sheet: `swapJudge` (always call `done()`), `bpHead`, `pickRow` serve both ways in. "Or pick", "Check my plan" (`checkPlan`) and "Build a plan around him" (`planAround`) solve the later weeks again before showing a figure.
- Chips: `RULES.chips` for this half, `chips2` for the next; use `setChip`, `chipsFor`, `chipOrder(c).pick`. A Wildcard or Free Hit week leaves the free-transfer count unchanged. A Wildcard already played is `state.squad.made.wc`.
- No "More" button, no folds inside tool sheets: a new tool gets its own button and sheet (`TOOLS`).

## Minutes

- **Your minutes** (`MY_MINS`, `fpllab.mymins.v1`, `minsBox`): any user's slider, counts in full, stays on the device, applied last (`applyMine`), originals in `p.mine0`. `oursAt(p, i)` is always our own figure; `siteEp`, `siteHand` for anything that must stay ours.
- **Minutes check** (`MINS`, Owner tools only): the owner's answers go to everyone through a GitHub issue and minutes.yml, for the coming gameweek only, and count halfway (Out in full). Never put issue text into a `run:` line.
- Use `weekMins(p)`, `play60(p)`, `hourAt(p, i)`, not raw fields. `p.av` in later weeks can be any share: ask `notBack(p, i)`, never `av === 0`. Call `minsChanged(id)` after changing MINS.

## Live

- `worker/src/live.js`: the `LiveGame` Durable Object reads FPL once for everyone; `poll` sets the pace and slows down as daily use nears the free plan's 100,000 requests. `site/live.json` is the fallback.
- Players carry `x`, FPL's points by match as [match, code, value, points, …]. Our provisional bonus is in `pts` and `b`, not in `x`. Without `x` the sheet shows the total only.
- `scoreTeam` is the only set of scoring rules. Call `attachLiveMine()` after changing `state.live`. Rank comes from the anonymous sample (`rankModel`); show `calc.show`, not `calc.live`. Typically 1 to 4% from FPL's rank.
- v6.84: team on the pitch (`livePitch`), points line by line (`openLivePlayer`, `livePoints`, rows always add up), a rival's team and net moves (`rivalHtml`, `netMoves`). Classes `.lt-`, `.lp-`, `.lw-`..

## Model 2027.01-b

- Team ratings: recency-weighted xG with 25% real goals, opponent-adjusted, last season as the start. Odds blended at about 50% (`fit_book_weight`). Players: share of team xG and xA, minutes model, DEFCON from action counts, bonus, saves, cards, 3,000 simulations.
- On: USE_MINUTES_RETURN, HABIT, REST, price and crowd minutes, CALM_GOALS, CALM_BONUS, OWN_RECORD_PRICE, OWN_MINUTES, FLAG_CHANCE, RETURN_SHARE, DEFCON counts, penalties passed down.
- **Tested and off, don't retry without new data**: home/away splits, extra recent form, ClubElo, Understat, 990-minute cap, availability decay, key-player effect, minutes extras, assist factor in points, shrinking high forecasts, more than 50% odds, past odds for later weeks, older seasons in the minutes model, FPL's figure blended in.
- Future weeks are projected as if fit (injured and doubtful players use `RETURN_SHARE`).
- Every setting fitted on past matches has a `_NOT_LAST` twin for last season's backtest (`SETTINGS_NOT_LAST`): refit both together, at the end of the season.
- Judge on squared error and bias, not MAE alone: low forecasts flatter MAE. A simple season average beats us on MAE; say so.
- Where we stand (FPL Bench's scoring, GW2-16, RMSE): ours 2.958, about 13% better than FPL's; behind Solio by 0.029 and FPL Review by 0.042. Getting to 14% by tuning isn't a goal. Main suspect: who will play.
- Safety net: `sanity_checks()` runs before anything is saved; a failure keeps the last good data and skips the publish. `json_safe()` keeps NaN out.

## Running the service

- Runs (UTC): 02:05, 08:00, 18:00, hourly in the last 12 hours before a deadline, 90 and 40 minutes before, 60 after. `nextNumbers()` in the app assumes 08:00 and 18:00. live.yml runs during matches.
- The `pages` group sits on publishing jobs only and never cancels. If a publish fails, start a fresh run; re-running a failed job doesn't work.
- Images are cached for hours: give a changed icon a new file name. When vendor/ changes, check_site.py prints the new solver cache name. `fpllab-data` and the solver cache are never cleared.
- Notifications stay off until the variable FPL_PUSH_URL is set (push/README.md). Never delete the `Hub` migration: that deletes every sign-up.

## Open items

- Never tried: a real iPhone or Android phone, Safari. (The live breakdown added up for all 31 players of the first GW19 match; not yet watched during play.)
- Review after 4 to 8 gameweeks: planner record, line-ups, crowd, flags, news and minutes reports. Check the 29 players the "rested" input moved after GW19.
- End of season: refit the minutes, crowd, DEFCON and other settings with their twins, `OWN_MINUTES` and `FLAG_CHANCE` included.
- Undecided: an AI reading press conferences (paid), notifications, a $30 scorer-odds test, a $5 a month Cloudflare plan. `FPL_TEAM_ID` belongs in a secret; `SGO_API_KEY` is unused. README screenshots are old.
