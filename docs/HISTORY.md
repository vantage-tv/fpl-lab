# FPL Lab: full history (moved from CLAUDE.md on 2 Jan 2027; later notes replace earlier ones)

A public Fantasy Premier League app (built by Charles). A Python engine pulls free data,
projects every player, explains every number in plain English, checks its own
accuracy, and writes `site/data.json`. A single-page app (`site/index.html`)
displays it. GitHub Actions runs the engine on a schedule and publishes the
site on GitHub Pages.

This project was built in a claude.ai chat, where nothing could reach the
internet except GitHub. **Several data sources have never had a real run**
(see "Not yet tested live" below). Verifying them is the first job here.

## Layout

- `engine/fpl_engine.py`: the whole engine (about 2,100 lines). Main entry:
  `build()`; command-line options in `main()`.
- `engine/build_preview.py`: inlines `data.json` into `index.html` to make a
  single shareable file.
- `site/index.html`: the app (vanilla JS, no build step). Loads `data.json`,
  or `window.FPL_DATA` when inlined.
- `site/history/`: saved pre-deadline projections (`gwN.json`), the elite
  manager sample (`elite_gwN.json`) and last season's backtest cache. The
  live accuracy log depends on these: never delete them.
- `.github/workflows/update.yml`: scheduled runs; commits `site/history`.

## Running

    pip install -r requirements.txt
    python engine/fpl_engine.py --cache .cache            # full run
    python engine/fpl_engine.py --cache .cache --offline  # skip online extras
    cd site && python -m http.server 8000

Options: `--team-id`, `--league-id` (or the `FPL_TEAM_ID` and `FPL_LEAGUE_ID`
environment variables), `ODDS_API_KEY` environment variable (optional),
`--no-live`, `--no-odds`, `--no-prev`. A full run takes a few minutes; the
last-season backtest is cached in `site/history`.

## Data sources

1. FPL Core Insights (github.com/olbauday/FPL-Core-Insights): the backbone.
   Match stats, every shot (location, body part, situation), cup and European
   minutes. This season and last. Tested.
2. Official FPL API: live prices, ownership, news, fixtures (rearranged and
   unscheduled games), FPL's price predictor, the user's team, mini-league
   rivals, top-500 manager sample, set-piece notes.
3. football-data.co.uk (AT MOST two downloads a week, only through `engine/football_data.py`, see v6.70): next-round odds and referees (`fixtures.csv`), past
   seasons' results with referees, cards and closing odds (`mmz4281/YYYY/E0.csv`).
   The odds parser was tested on real rows of `fixtures.csv`.
4. The Odds API (optional key): odds on every run.
5. ClubElo and 6. Understat: both switched OFF (USE_CLUBELO / USE_UNDERSTAT =
   False); see v6.18. The Odds API also supplies anytime-goalscorer prices
   (display only, see v6.28).

## Not yet tested live

These were written against documented or observed formats and unit-tested on
sample data only. On the first real run, check each one works and fix any
parsing problems:

- Official FPL API: `overlay_api` (prices, news, fixtures overlay),
  `import_team`, `import_league`, `import_elite`, `fetch_set_piece_notes`,
  `price_info` with FPL's `price_change_*` fields.
- football-data.co.uk season files and the referee table, plus
  `fit_book_weight` (closing-odds calibration).
- ClubElo `fetch_elo`.
- Understat `fetch_understat` (the site's structure may have changed; it
  fails safely).
- The Odds API reader.

The Model tab lists which sources each run actually used (`meta.sources`).

## Model decisions (all evidence-based; keep it that way)

- Team ratings: recency-weighted xG (25% real goals), opponent-adjusted,
  league-wide home advantage, last-season and ClubElo starting points.
- Player projections: share of team xG and xA, expected minutes, DEFCON,
  bonus, saves, cards, Poisson points; 3,000 simulations per player for haul
  and blank chances.
- Style matchup (shot zones, headers, set pieces, fast breaks): capped at
  ±15%. This is the least proven part. The Tavernier captaincy case rests on it
  partly, so watch it in the live log.
- **Home and away splits are context only.** Tested on 369 matches; team-
  specific splits made goal predictions worse at every strength, so
  `VENUE_IN_MODEL = False`. They appear in every explanation but don't move
  numbers.
- **Lab score (current).** `lab_tuning()` picks the FPL weight by average
  error on both seasons' backtests and currently chooses 0%: Lab points are
  the model alone, and FPL's figure is never used straight after a 10+ haul.
  The captain bonus (kappa) is the smallest setting within 0.5 points a week
  of the best, currently 0 (plain Lab points). Earlier notes below that say
  60/40 or kappa 3 are history (fixed in v6.20-6.21 after a backtest fault).
- Bookmaker odds for the coming round are blended at the weight fitted from
  closing odds (`fit_book_weight`), about 50% since v6.64 (refitted each run; it only leaves 50% if both seasons
  agree).
- Future weeks are projected as if each player is fit (USE_AVAIL_DECAY =
  False); booking-ban risk is applied (CARD_BANS, v6.31). The 990 team
  minutes cap (v6.30) is OFF since v6.48 (see below). MODEL_VERSION in the engine is shown on the Model
  page with the data run time and the commit.

## Writing style (Charles cares about this)

- Plain, natural English explanations with the actual numbers and ranks in
  them, for example "2nd of 97 midfielders" or "the most in the league".
- Sentence case. Typographic apostrophes and quotes in user-facing text (’ “ ”).
- Honest: say when something is untested, a small sample, or made
  predictions worse.

## Changes since the first upload (v5.2)

- Engine: `narratives()` writes plain-English reasons behind team and player
  numbers (schedule faced, one game skewing an average, where chances come
  from, red cards, missing players, trends, finishing luck). Short versions
  are appended to the Fixture and Clean sheet reasons as "Why: ...".
- App: season-total xG, xA and xG plus xA sorts; filters in a bottom sheet
  opened from a floating button; sticky Close and action buttons at the
  bottom of every sheet; icon tab bar; bigger tap targets; tapping the
  current tab scrolls to the top.
- The live repo already had a fix in `overlay_api` (API numbers sent as
  text); this version keeps it.

## Changes in v6

- Exact solver: `buildLP`/`readPlan` in `site/index.html` build a mixed-integer
  programme (squad, XI, captain, transfers, banked free transfers, hits, bank)
  and solve it in the browser with HiGHS (WebAssembly, `site/vendor/`, MIT
  licence). Captaincy in week one uses the Lab captain score. A stress test
  re-solves six times with ±20% noise. If WebAssembly can't load, the app falls
  back to the quick beam-search planner and says so.
- Pitch view with team colours (plain coloured shirts, no crests), gameweek
  stepper, captain/vice and bench swaps that keep a legal formation.
- Your minutes: per-player overrides stored on the device. Uses `epf` (each
  player's projection at 88 minutes) from the engine to rescale points.
- Season review (needs `FPL_TEAM_ID`): `season_audit()` scores every transfer
  against keeping the player, every captain against the best in the XI,
  bench points and rank by week.
- "In plain terms" summaries for every team and regular player
  (`plain_summaries()`), plus a tap-for-meaning glossary.
- "What changed" card: since the user's last visit (stored on the device),
  or since the previous run (`site/history/last_run.json`, `run_changes()`).
- Percentile radar on player sheets and in head-to-heads.

## Changes in v6.1

- Teams tab: form league table (all, home or away; last 5, last 8 or season;
  real or expected points), built in the app from each team's `results`.
- Team sheets open with a plain-English outlook: model ratings against real
  league position, whether results match performances, and what the next
  fixture means for their attackers and defenders.

## Changes in v6.2 (all in site/index.html)

- Player sheets open with a "this week" paragraph (opponent, share of team
  xG, rank among his position, clean sheet odds, likely scores).
- Week tab: In form (players' xG, xA, xG plus xA or points over the last 4, 5
  or 8 games, against their season rate).
- Teams tab: head to head between any two clubs, with the likely result if
  they meet in the next six gameweeks.
- Fixtures tab: likely scores for every match, and fixture swings (next
  three against the last three, and the three after that).

## Changes in v6.3 (site/index.html)

- Planner rules, saved on the device: keep (locked in every plan), sell by
  GWx, buy by GWx, never buy. Set from any player sheet. Passed to the solver
  as `forced`, `sellBy`, `buyBy` and `banned`; `maxHits` and the horizon
  (3, 4 or 6 gameweeks) are options too. Infeasible rules show a message.
- Drafts: save a solved plan with its rules, compare drafts by gain, reload a
  draft's rules.
- The solver now starts a fresh HiGHS instance per solve and retries with a
  smaller player pool if the WebAssembly build crashes (it occasionally does
  on larger models, and with mip_rel_gap below 0.005).

## Changes in v6.4 (planner)

- Drafts are workspaces (Draft A, B, ...), each with its own locks, bans,
  sell-by and buy-by rules, chip choices and settings, saved on the device.
  The planner panel in the Squad tab has Lock and Sell-by on every squad
  player, and a search to Buy-by or Ban anyone else. Player sheets and the
  pitch have the same controls.
- Chips in the solver: Triple Captain, Bench Boost, Free Hit (separate
  one-week squad) and Wildcard, each "off", "solver decides" or a fixed week.
- Settings: hits (allowed, at most one, none), horizon (3, 4, 6), how much
  later weeks count (decay 1, 0.9, 0.8), value of a banked free transfer.
- Alternatives: the next two plans with a different first week (no-good
  cuts on week-one buys). Per-move "why" bars show the points each move adds
  week by week. Draft comparison table.
- Selling prices: `selling_prices()` in the engine (from FPL transfer
  history, needs FPL_TEAM_ID) or "What you paid" on a player sheet.
- HiGHS upgraded to 1.15.4 (1.8.0 crashed on chip models). The inlined
  preview loads it with `instantiateWasm`; the hosted site uses
  `vendor/highs.wasm`. Each solve uses a fresh instance and retries with a
  smaller player pool on failure.

## Changes in v6.5

- Adjusted xP: `formMult()` = team xG per game over its last 4 matches
  (`results`) / league average over the same games; `adjXP()` = Lab points ×
  that. Shown on player sheets, as a sort and on the Teams list. Display only:
  the main projection already weights recent team form, so it isn't fed back in.
- Split difficulty: `fdrAtt()` from the opponent's season xG conceded per game,
  `fdrDef()` from their xG created, each banded 1-5 by rank. "Split" is now
  the default Fixtures view; a two-part badge appears on player rows and sheets.
- Variance spotter: `variance()` over the last 4 games (form rows carry
  started, goals, assists): flags "Due a return" when xG+xA >= 1.0 and the
  expected goal/assist points exceed actual by >= 4. Sort, Week tab list, row
  highlight.
- Minutes security: `minutesSecurity()` traffic light from starts and minutes
  over the last 5, plus injury and suspension flags, on rows, sheets, the pitch
  and the planner.
- Engine: `fpl_session()` shared FPL API session with retries and backoff.

## Changes in v6.6

- Penalties separated: player shares use non-penalty xG; each team's penalty
  xG per match (`penalty_rates()`, shrunk) goes only to the current
  first-choice taker (`taker`). Points breakdowns have a separate "pens".
- Recent form tested (`FORM_TEST`): extra last-4 form weight (FORM_W_ATT /
  FORM_W_DEF) and heavier recency both predicted goals worse on 370 matches,
  so they stay at 0; team ratings now use TEAM_DECAY = 0.95 (slightly better).
  `recent_form()` ratios are exported as `rform` for the app's what-if.
- App: slice × pie on player sheets, sorts and head-to-heads; team trend
  words (strong/average/weak attack, hot to cold); Adjusted xP now a what-if
  applied to attacking points only, using recent form against the team's own
  rating; plain-number fixtures (expected goals and clean sheet %) replacing
  the 1-5 bands; "why A beats B" from six-week component breakdowns (`bd6`).

## Changes in v6.7 and v6.8

- Glanceable visuals: trend pills (hot to cold) with a four-game form strip;
  trend arrows on player rows; points split into a coloured bar (rows, sheets,
  six-week view); "If form continues" two-bar card; form map (attack quality
  against recent trend) in the Teams tab; colour key from the header.
- Fixture grades as phone-signal bars (Att = goals expected, Def = clean
  sheet chance; five bars best) on rows, sheets, the pitch and the ticker.
- What-if switches in the header: Form (recent form continues, attacking
  points only) and Home/away. The engine runs a second projection pass with
  VENUE_IN_MODEL = True (`epv` per player, `lhv`/`lav` per fixture) for the
  Home/away view; the default projections keep it off, as tested.
- xGC: home and away xG and xGC on team rows and sheets, sorts by home and
  away xGC, and venue sentences on player sheets.
- Trends tab (Trend spotter): next-four forecast vs last four (dumbbell),
  heating up / cooling down with reasons, players to get ahead of, surprise
  runs (`trend_signals()` surprise = last two games against forecast) with
  BREAKOUT_TEST evidence, and a track record of this season's calls.
  FUTURE_TEST: rises of 0.3+ xG a game called right 89% of the time.

## Changes in v6.9

- Header switches removed. The Week tab opens with a "This week" strip:
  deadline countdown (first kick-off minus 90 minutes) and four tappable
  cards: captain, best move, heating up, watch out (`thisWeekStrip()`).
- What-ifs inline: player rows show a Form or Home/Away record chip only when
  that view would move him by 0.5 points or more (`whatIfChips()`); player
  sheets show all three numbers in one card (`scenarioCard()`).
- The whole-app Form and Home/away switches now live in the Model tab; when
  one is on, a quiet line under each page title says so.
- Colour key opens from an "i" button beside every page title.
- Quieter rows: reason chips and the thin points bar are lighter so the name,
  minutes light, signal bars and the number lead.

## Changes in v6.10

- Player sheets: "Expected this week" card (`plainCard()`): one solid bar for
  the projection, a lighter band for the form and home/away what-ifs, and a
  plain sentence for each, plus a trust hint.
- Verdicts (`buildVerdicts()`): Buy / Watch / Don't buy for players you don't
  own, Hold / Sell for yours, with Strong or Lean and a short reason. Based on
  rank among same-position players within ±£0.5m over six weeks, whether a
  cheaper nailed player projects more, affordable upgrades (owned), minutes,
  rotation, fixture trend, price falls and the active draft's plan. Respects
  planner bans. Shown on sheets, rows, the pitch (Sell badge) and as a filter.
- Teams page: compact tiles (attack/defence bars, trend pill, next three
  fixtures for A and D, one FPL call); all other detail moved to the team
  sheet. New Quality map (attack against defence). Sort is now a dropdown.

## Changes in v6.11

- Install as an app: `site/manifest.json`, icons, `site/sw.js` (network first,
  falls back to the cached copy offline; never caches live.json).
- Squad tab: fixture grid for the whole squad (next six; Att colours for
  MID/FWD, clean sheet colours for GK/DEF) and a chip calendar to the end of
  the first half (best TC, BB and FH weeks from `chipPlan()`).
- This week strip: captain confidence meter (gap between the top two Lab
  captain scores), rival threat card (mini-league owners, or top-500 owners
  when no league is set), live card when `site/live.json` is recent, and a
  "How did we do?" review: a forecast snapshot is saved on the device before
  each deadline and scored from the players' match rows once the gameweek is in.
- Player sheets: better options at the same position and price under Sell,
  Don't buy and Watch verdicts. What-changed card includes verdict changes.
- `engine/live.py` + `.github/workflows/live.yml`: every 15 minutes in match
  windows, only while a gameweek is in progress; live points, provisional
  bonus (FPL tie rules) and auto-subs.
- `deadline_reminder()`: one ntfy.sh notification 10 to 34 hours before each
  deadline, if the NTFY_TOPIC secret is set; sent gameweeks kept in
  site/history/notified.json.

## Changes in v6.12

- Pick score (`buildPick()`, PICK_W): z-scores within position of value over a
  typical nailed player within ±£0.5m (ep6 minus their median), timing (next
  three against the three after), minutes (starts and minutes in the last 5)
  and ceiling (share of team xG + xA), weighted 0.745 / 0.147 / 0.065 / 0.037,
  then a percentile against regular starters (3+ starts in the last 5).
  Weights fitted on 2025/26 (nine cutoffs, six-week targets, held-out weeks):
  85+ beat others at their price by 4.6 points over six weeks; underlying
  form and price momentum added nothing.
- Verdicts read off the score: Buy 85+ with green minutes and no rotation flag,
  Watch 65 to 84 (or 85+ with a minutes or rotation issue, with a trigger),
  Don't buy under 65. Sell when an affordable replacement adds 3+ points more
  than a free transfer (1.5), or out, or rarely starting, or in the plan.
- Sheet shows a score ring (segments for each part, coloured good/okay/weak).

## Changes in v6.13

- "Where his points come from" on player sheets is now blocks (`pointBlocks()`):
  half a point per block this week, one point per block over six weeks, rows
  sorted biggest first. Dashed outline blocks show what he's missing against
  a typical nailed player at his position; a thin line marks where a typical
  one stops when he's above (`typicalBreakdown()`).
- Player type tag (`playerType()`): Goal threat, Creator, Clean-sheet
  defender (with a goal threat), Attacking defender, DEFCON earner, Bonus
  magnet, Save-heavy or Clean-sheet keeper, All-rounder. Shown on the card and
  on player rows (replacing the thin points bar).
- One plain sentence on the main source of points and his floor if he
  doesn't return.

## Changes in v6.14

- Players tab: "Pick score" sort (ties by six-week points); every sort can be
  flipped by tapping it again in Sort and filter, or with the arrow button
  beside the summary row (`state.pl.dir`); when sorting by pick score the list
  is grouped under Buy, Watch, Hold, Sell and Don't buy headers.

## Changes in v6.15

- `note_source()` / SOURCE_NOTES: every data source that isn't used records
  why (HTTP status, missing secret, not published yet) in `meta.source_notes`;
  the Model tab shows the reason and what each source is for.
- ClubElo fetch now tries https then http, today then yesterday, through the
  shared session, and reports when team names don't match.
- Model tab: "Where team ratings come from right now" bar (this-season share
  = effective decayed matches / (that + TEAM_PRIOR_MATCHES)). Prior weight
  re-tested on this season's matches (GW3-9 and GW7-9): 4 matches is about
  optimal for goals; no prior was worse.

## Changes in v6.16 (draft on the pitch)

- Pitch shows the active draft's squad for the selected gameweek
  (`draftIdsAt()`), with In and Sell badges on the shirt's corner and one
  signal bar per player (Def for GK/DEF, Att for MID/FWD).
- Tap a player > "Transfer out": replacements at that position within
  selling price + draft bank, club limit and bans respected, sorted by pick
  score with points gained to the end of the horizon (`openTransferOut()`).
- Draft moves are stored per draft (`RULES.moves`); `draftState()` tracks free
  transfers (FPL roll-over rules), hits and bank by gameweek; the draft bar
  shows them with the six-week points change. Undo, reset, "Let the solver
  finish this" (moves become buy-by/sell-by rules via `draftRules()`), and
  "Make GW moves my squad".

## Changes in v6.17

- Understat: requests getLeagueData the way the maintained understatapi fork
  does (session, X-Requested-With, then with Referer and a browser
  User-Agent), parses with r.json(), and records the status, content type
  and first characters of the reply if nothing parses.
- ClubElo: the last good ratings are saved to site/history/elo_last.json and
  used for up to 14 days when the site is down (noted on the Model tab).

## Changes in v6.18

- USE_CLUBELO = False: an Elo built from every result since August 2025 made
  this season's predictions slightly worse (goals log-likelihood -1.4863 v
  -1.4822 on GW3-9, -1.3733 v -1.3705 on GW7-9), and ClubElo returned 502.
- USE_UNDERSTAT = False: its data address returns an HTML page to GitHub's
  servers; it only fed the second-opinion figures. The Understat sort is
  hidden when there's no Understat data. Both switches can be turned back on.

## Changes in v6.19

- AVAIL_DECAY (GK 3%, DEF 4%, MID 4.5%, FWD 3.5% per week ahead, floor 78%):
  applied to weeks two onwards only, from the fall in the share of expected
  starters still playing 60+ minutes each week ahead (2025/26). Next week's
  projection is unchanged.
- Form rows now also carry touches, accurate passes and box touches; the app's
  role tracker (`roleTracker()`, midfielders only) labels each game deep, mixed
  or advanced from passes per 90 against the midfield median. Display only.
- UI: sheets size to the visible screen (dvh) and always open at the top;
  equal-height footer buttons; map labels placed to avoid overlaps with a halo;
  compact form table; fixture cells show opponent plus two coloured numbers.

## Changes in v6.20 (backtest fault fixed, blend re-tuned)

- Fault: 2025/26 snapshots up to GW10 store FPL's blank "chance of playing"
  as 0, so `availability()` treated available players as unavailable in
  backtests (next-week projections near zero after GW6 and GW10). Fixed:
  status "a" means fully available. Live runs were not affected.
- site/history/backtest_2025-2026.json regenerated: model now beats FPL in
  35 of 35 gameweeks (MAE 2.05 v 2.29; was 27 of 35).
- Re-tuned from the clean backtest: FPL weight in Lab points 5% (was 40%),
  captain kappa 0 (plain Lab points picked best: 7.3 a week v FPL's 5.1).
- HAUL_TEST: for players with a 10+ score in their last three, FPL projected
  5.77, our model 3.81, actual 3.55; best FPL weight 0. FPL's figure is left
  out for those players (`hot_fpl_off`).

## Changes in v6.21

- `lab_tuning()` now picks the FPL weight by average error (the measure the
  app reports): 0% on the clean backtest (0% beat 5% in every one of 2,000
  resamples of the 35 gameweeks; 5% was marginally better only on squared error).
- Captain bonus (kappa): the smallest setting within 0.5 points a week of the
  best is chosen, because ~35 picks can't separate smaller gaps; currently 0.
- Minutes lights also turn yellow when the model's rotation factor for the
  coming gameweek is under 0.85.

## Changes in v6.22

- Captain section: swipeable cards (FPL Lab pick, The easy choice, Ceiling,
  Gain rank, Top 500's pick; `CAP_MODES`, `captainSwipe()`), each with an
  outcome bar and a plain sentence; tapping one drives the full captain card
  and list below. "Captain compass" (`openCompass()`) opens in a sheet.
  Top 500's pick uses top-500 captains once FPL reveals them (elite gw equals
  the coming gameweek), otherwise top-500 ownership, otherwise overall.
- Outcome tags (`outcomeTags()`): Ceiling (top-15% haul chance for his
  position, 12%+ haul, blank under 30%), Boom or bust (top-30% haul chance,
  blank 35%+), Safe floor (blank 22% or less).
- Safety net (`sanity_checks()`): player count, fixtures, share of regular
  players with a projection of 1+, impossible values, backtest error range.
  On failure the engine writes site/history/last_failed.json, doesn't touch
  data.json and exits 1, so the deploy is skipped and GitHub emails the owner.
  Results show on the Model tab.
- Settings export and import (all fpllab.* local storage) on the Model tab.

## Changes in v6.23

- Home (was Week): greeting with first name (`D.my.first_name`), opens on
  Home unless the page is refreshed; swipe row of cards (`homeCards()`) in
  priority order: deadline check, price falls, watch out, your captain (from
  your squad, naming the best overall pick if you don't own him), chip tip in
  its week, best move, league edge, rising prices, best fixtures,
  differential, chip tip, heating up.
- Captains: "From my squad / Anyone" switch (`state.capSrc`); a note when the
  overall pick isn't in the squad.
- Live card becomes a "GW review" once live.json has done=true, until the
  next deadline (live data is accepted at any age; the card decides).
- Rotation: a midweek game already played before the league match uses what
  the player actually did. Rested (under 30 minutes) removes the rotation
  penalty and flag. Boosting rested players was tested on this season's
  backtest and made it worse (no boost 2.080 MAE, a quarter 2.088, a half
  2.099), so RESTED_BOOST = 0.
- Leagues: `import_all_leagues()` reads every non-system classic league from
  the manager's entry (up to 8), keeping everyone in leagues of 25 or fewer,
  otherwise the top 3 plus 10 either side of the manager; requests are cached
  across leagues. `D.leagues`, with `D.rivals` = the chosen one (dropdown in
  Rivals, remembered in local storage). Rivals shows rank, gap to the
  manager above, the leader's gap and weak spot, and "To get ahead" picks.
- Home no longer has Differentials, Luck and In form; the Players tab has
  quick views (Differentials, In form, Due a return) and player sheets show
  status chips.
- Bookies view: match cards (win/draw/loss bar, odds and model goals bars, a
  plain sentence on what the disagreement means). Luck table: diverging bars
  with Lucky/Unlucky tags. Form table uses Over-/Under-performing.

## Changes in v6.24

- Player rows: no left bar for "Due a return" (the tag says it); position
  labels (`posLab()`, GK amber, DEF green, MID blue, FWD red) in rows and
  sheet headers; small pills no longer wrap.
- Club accents (`clubCol()`): a team-colour strip on captain cards, the
  captain card, player sheet headers, and a two-team strip on bookies cards.
- Form table tags: "▲ Over" / "▼ Under" / Strong / Steady / Poor with a short
  line underneath (expect a drop, expect a rise, and deserved...).

## Changes in v6.25

- USE_AVAIL_DECAY = False (owner's decision): future weeks are projected as
  if the player is fit, and news changes them when it arrives. The decay
  skewed comparisons between weeks (chip timing, when to transfer). The
  backtest showed later weeks run high partly because of injuries; expect
  that in the accuracy log.
- Triple Captain card: notes that weeks are compared as if fit, and when the
  top two are within 0.5 points, says the sooner one carries less risk.
- Risk of waiting (`WAIT_RISK`, `waitLine()`): information only, never applied
  to projections. 2025/26 share of nailed players (4+ starts in last 5) no
  longer playing 60+ minutes k weeks later, pooled: about 3.2 points per week
  beyond the next (keepers 70% of that), capped at 30%. Shown on the Triple
  Captain card and on later-week transfers in both plan views.

## Changes in v6.26 (data file failed to load, 7 Nov)

- Cause: mid-gameweek, a just-finished match had no xG yet, so a team's
  "surprise" figure was NaN; Python wrote NaN into data.json, which browsers
  reject as invalid JSON, so the whole app showed "The data file didn't load".
- Engine: the surprise figure skips matches without xG; `json_safe()` turns any
  NaN or infinity into null, and data.json is written with allow_nan=False and
  re-read as strict JSON before it's saved.
- App: `loadData()` tolerates stray NaN values, keeps a copy of the last good
  data in the Cache API and falls back to it (with a note) if a load fails,
  and shows the real reason instead of a generic message.

## Changes in v6.27

- live.py: done = every fixture finished or finished_provisional (all matches
  over); final = every fixture finished (bonus confirmed). The app also treats
  a gameweek as over once data.json covers it (meta.last_gw >= live gw), so
  the card switches from "Live" to "GWn review".
- Squad sync: when the imported FPL team (D.my) is for a later gameweek than
  the squad saved on the phone (state.squad.syncedGw), the app loads the FPL
  team automatically. Planner drafts are separate and unaffected.
- Review card: scores the team actually played (from live.json for that
  gameweek: total, captain, multipliers) against the projections saved before
  the deadline (now saved for every player projected 0.5+), and shows the
  app's suggested XI separately when it differs.

## Changes in v6.28

- Rows (`playerRow`, `rowTag`): position, verdict and one tag chosen by the
  view; the rest moved to the player page.
- Player page tabs (`state.ptab`): Overview, Stats, Fixtures, Role.
- Navigation: five tabs. `#future` redirects to Teams > Trends; the Model page
  is behind the gear icon (`#model`). `segMore()` keeps three views up front
  on Home, Fixtures and Teams and puts the rest under "More".
- Status strip (`statusStrip`), data freshness warning after 16 hours
  (`freshness`), search (`openSearch`), watchlist (`fpllab.watch.v1`,
  Home card and Players quick view), what's new banner (`APP_VERSION`,
  `WHATS_NEW`: update both with each release), first-visit guide
  (`openGuide`), app colour (`applyAccent`, CSS --accent), verdict track
  record on the Model page (`fpllab.track.v1`, device-only).
- Wide screens (1000px+): sheets open non-modally as a right-hand panel
  (`dialog.side`, `body.sheet-open`).
- Map panels use classes (.qz-*, .qlab[data-q]) with dark-mode colours.
- Goalscorer prices (`fetch_scorer_odds`): The Odds API event-odds endpoint,
  market player_goal_scorer_anytime, regions=us (soccer props are US books
  only), fetched once a day within 4 days of the gameweek, cached in
  site/history/scorer_odds.json, exported as player `gs` = {p, n}. Display
  only; NOT used in projections. Parsing and matching are tested on simulated
  replies only: check the first live run's "Goalscorer prices" log line.

## Changes in v6.29

- Outcome tags: Boom or bust tightened to haul chance in the top 20% of his
  position and blank chance 40%+ (was top 30% and 35%); about 9 of the top
  200 players instead of 24. Thresholds are judgement, not fitted.
- `outcomeLine(p)`: a plain sentence with the player's numbers and a
  tappable glossary term on the Overview and Role tabs; glossary entries
  `boom`, `ceiling`, `safe`.

## Changes in v6.30

- Draft limits (per draft, in RULES): `defClub` (keeper plus defenders from
  one club; a club already above it may stay but not grow) and `gkMax`
  (keeper price cap; an owned keeper may stay). Enforced in `buildLP` and in
  the pitch replacement list; shown in the plan summary.
- `cap_team_minutes()` (TEAM_MINUTES_CAP): scales a team's expected minutes
  and playing chances down when its available players add up to more than
  990. Backtest: last season 2.054 -> 2.043 MAE, this season 2.066 -> 2.067
  (no team currently exceeds 990). Reported in the safety checks.
- Hourly runs (cron "20 * * * *") gated by a `gate` job that only lets them
  through in the 12 hours before FPL's next deadline.
- `decisions_vs_luck()`: per gameweek, the starting XI's expected points (from
  this season's backtest projections, i.e. the model rebuilt with data
  available before each deadline) against actual; captain decision cost and
  luck; transfer expected against actual gain. In data.my.luck; shown in
  Season review.
- Tag checks (`tagChecksHtml`, Model page): device snapshots now store each
  player's outcome tag, haul and blank chances and Due a return flag; once a
  gameweek finishes, each tag's actual haul and blank rates are compared
  with what the simulations said and with everyone projected 2.5+.

## Changes in v6.31 (yellow-card bans)

- CARD_RULES: five league yellows within a club's first 19 league matches = one
  match ban; ten up to and including match 32 = two matches; served in the next
  league match(es); cup and European cards don't count.
- `ban_chances()`: a small state model over each player's upcoming league
  fixtures (yellows so far, ban matches left), using his booking rate scaled by
  CARD_RISK_SCALE = 0.5 and his expected minutes. It gives the chance he's
  available for each fixture (multiplied into that fixture's points) and the
  chance a ban for the next threshold starts within the shown six gameweeks.
  CARD_RISK_SCALE fitted on 2025/26: players on 4 yellows by GW15 were banned
  57% of the time against 77% predicted at the full rate (best scale 0.45-0.55
  across three groups). Next-week projections are unaffected (a ban can only
  start after a booking).
- Exported as player `cards` = {y, need, by, ban, left, risk} for players within
  two yellows of a threshold. App: 🟨 chip on rows (one booking away), a plain
  sentence on the player's Overview, a "Booking watch" Home card for your own
  players, and a glossary entry.

## Changes in v6.32-6.33

- Team tiles sort (`teamSorts()`): Overall, At home and Away groups, including
  home and away xG scored and conceded, goals, points a game and xG
  difference; the chosen figure and rank show on each tile.
- Fixed a name clash: the verdict track record is `verdictTrackHtml()`;
  `trackRecordHtml()` is the Trends page's record of trend calls.
- Planner pitch (`pitchView`, `pitchHeader`, `teamOutlook`, `movesLine`): the
  projection on a badge on each shirt (or price or ownership, `state.pitchShow`),
  fixtures as chips coloured by difficulty, captain shows his own score with a
  C or TC badge, bench greyed and numbered in substitution order, a compact
  header (free transfers, bank, chip for this gameweek written to
  RULES.chips, gameweek arrows, a menu for draft actions), the drafted
  transfers for the gameweek with per-move undo, and the team's projected
  total with the chance of 40, 60 and 80+ points (normal approximation from
  each player's simulated spread, scaled for later weeks; players treated as
  independent).
- Trends (`trendRows`): one row per team, last four against next four xG per
  game, a change bar, attack or defence (`state.trendMode`), best change first.

## Changes in v6.34

- `actionLabel(gain, hits)`: Worth doing (free, gain >= FT value + 2.5),
  Marginal (>= FT value), Not worth it; with hits: Worth the hit (net >= 2),
  Marginal hit (net >= 0), Not worth the hit. FT value is RULES.ftv (1.5).
  Shown on Home's best move and each drafted transfer.
- `hitCard(i)`: for a gameweek where the draft takes a hit, judges the moves
  beyond the free transfers (the last ones added): gain over the window,
  cost, net, payback week (only if it ends ahead) and a rough chance it comes
  out ahead (normal approximation from simulated spreads). The replacement
  list shows each player's payback week when the move would cost a hit.
- Fixtures: a "One week" window with a gameweek stepper (`state.fxOne`).
- Model page: rolling four-week accuracy chart, version section.
- Players: the position, search, quick views and sort sit in a sticky block.

## Changes in v6.35 (Phase 2)

- Confidence (`confidence(p)`): High if he started all of his last five league
  games, Medium for 3-4, Low for 0-2; a doubtful flag lowers it a step.
  Tested on both backtests (projected 2+): typical miss as a share of the
  projection was 0.66 / 0.76 / 0.81 last season and 0.67 / 0.75 / 0.84 this
  season, consistent by position. Season minutes made no difference, so they
  aren't used. Shown in the player header (`triple`: Expected, Risk,
  Confidence), the evidence line and the three decisions; never on rows.
- `threeDecisions()` on Home under What's new: captain (with confidence),
  best transfer (action label) or hold, and the most urgent alert.
- Look-ahead (`state.ahead`, `fpllab.ahead.v1`, 1-6): Players "over your
  look-ahead" sort, transfer ideas (`horizonN`), drafted move gains, the hit
  check and the planner horizon (RULES.H, minimum 3). Verdicts and pick
  scores stay on six weeks (the window they were fitted on).
- Disagreements: `disagreement_record()` in the engine (meta.disagree, gap
  1.5, both seasons' backtests): when we're lower than FPL we were closer 76%
  (last season) / 75% (this), when higher 44% / 46%, though the average
  actual sits nearer ours. Players quick view "Disagreements", a line on the
  player Overview, and "Do our disagreements pay?" on the Model page.
- Line icons (`icon()`) replace emoji; loading placeholder in index.html;
  focus moves into sheets and back to the opener; page changes announced
  through #announce.

## Changes in v6.36

- Bug fixed: the v6.33 Trends rows reused the `.tbar` class, which the team
  tiles already used, so tile rating bars were positioned absolutely and spilled
  out of the tiles. Trends bars are now `.trbar`.
- Team tiles (`teamTile`): attack and defence as two big numbers with a short
  bar under each (`.tnum`, bars clamped to 0-100 and clipped), and the next
  three opponents named in chips coloured by difficulty for attackers (A) and
  defenders (D) (`.tfx`); doubles show both opponents. Tiles clip overflow.

## Changes in v6.37

- One weeks slider (`weeksSlider(ctx)`, input `.wkrange`): Players and Squad
  1-6 (projections), Fixtures 1-10 (`FXLIST()`); shared value `state.ahead`
  (`fpllab.ahead.v1`). The label follows while dragging ("input"); the page
  re-renders on release ("change"). Players shows a note when the shared value
  is above 6. At 1 on Fixtures it becomes "One week" with gameweek arrows.
- Fixtures: the Split view is now "Fixtures" with For attackers / For defenders
  / Both (`state.splitSort` att|def|both). Both shows goals on top and
  clean-sheet chance underneath, each coloured for its side; the Run column
  has A and D tags and bars; sorting is by the two average difficulty grades
  together, or by A or D (`state.bothSort`). The old "Attack only" and
  "Clean sheets only" ticker modes redirect here.
- `openMatch()`: tap a fixture for expected goals, result chances, likely
  scores, clean sheets and the referee (from D.fixtures). `openFxHelp()`
  holds the full explanation; the page keeps one line.
- The grid sits in a scroll box (.fxgrid) so the gameweek row stays in view;
  teams you own players from show a count badge (i.mine).

## Changes in v6.38

- Sort and filter sheet (`openFilters`): one-row Position and Verdict, a
  two-handle price slider (`state.pl.min` / `max`, 0 = no limit), an
  ownership cap slider (`state.pl.own`, 0 or 100 = any), switches for Nailed
  only (4+ starts in the last 5) and Hide injured and doubtful (`pl.nailed`,
  `pl.fit`), a sort dropdown with a direction switch, a live "Show N players"
  count (`filterCount`) while dragging, and Reset all. Changes re-render the
  list behind and reopen the sheet at the same scroll (`refreshFilters`).
- The sheet title no longer shows a focus outline when focus moves to it.

## Changes in v6.40

- Bottom bar has six tabs: Home, Players, Fixtures, Captain, Teams, Squad.
- Captain tab (`viewCaptain`): the five lens cards (`captainSwipe`, unchanged),
  From my squad / Anyone, then the chosen lens's top eight as rows
  (`capRow`): the first opens expanded with the outcome strip, the top-500
  line and the full reasons; others expand on tap (`state.capOpen[lens]`).
  Below: the compass drawn on the page (`compassSvg`), Triple Captain timing
  (`tcLine`, from `chipPlan`) and the captain record (`capRecord`, from
  data.my.luck).
- Outcome strip (`outcomeStrip`): blank / 3 to 9 / 10+ in one bar with a
  "ten weeks like this" sentence. It replaces the 15-bar histogram on player
  pages and in Compare (`histogram()` is no longer used).
- Home (`homeCommand`, replaces `thisWeekStrip`): phase-aware (`phase()`:
  deadline, live, review) stacked cards: three decisions, Your XI, captain
  (Expected, Risk, Top 500, rank-safety line, link to Captain), transfer with
  its action label, alerts as chips, chips when within two gameweeks, leagues.
  The old Captains / Prices / DEFCON / Model vs FPL / By position switch left
  Home; `viewWeek` now only adds What changed and special gameweek notices.
- Squad: Team, Plan, Season, Rivals (`state.squadView` mine|plan|season|rivals).
  Team: alerts, Pitch/List switch (`state.sqShow`), links to the Captain tab
  and the squad fixtures sheet (`openSquadFixtures`), folded Health check and
  Squad source. Plan: folded settings (inputs + `plannerPanel`), the solver,
  drafts compare, folded Quick single transfers and Chips and wildcard. The
  planner's "Plan ahead" control now follows the look-ahead slider.
- Players view switch (`state.plView`): Players, Model vs FPL (`vsFplView`:
  paired bars with both projections and the gap, the track record banner,
  We're lower / We're higher), Prices (`pricesView`, progress bars, "yours"
  markers), DEFCON (`defconView`), By position (`byPosView`, best XI on a
  pitch). The Disagreements quick view opens Model vs FPL.

## Changes in v6.41

- Squad tabs: Team, Season, Rivals (the Plan tab is gone; old "plan" state maps
  to Team). Team: alerts, draft tabs and FPL transfers and bank (`draftTabs`),
  Pitch/List, the pitch, the solve bar (`solveBar`: Solve plus "Rules · n" and a
  one-line summary from `rulesLine`), the plan week by week (`planTimeline`:
  one row per gameweek, actions Put on my pitch (`applyPlanToDraft` writes the
  plan's moves into RULES.moves), Other plans, Stress test, Compare drafts,
  Solve again), then folded Chips and wildcard, Health check, Squad source.
- Rules sheet (`openRules`): per player Can sell / Keep plus a Sell by select,
  buy-or-ban search (`rulesFound`), free transfers and bank as steppers marked
  "from FPL" with Reset to FPL (D.my.ft / D.my.bank), hits, saved-transfer
  value, later-week weight, chips you have (pills) and per chip Don't use /
  Best week / GW, limits. It refreshes in place after every change (render()
  calls `refreshRules` while it's open), so it never closes on you.
- Folds remember being open (`state.folds`, details[data-fold], restored in
  render()). Fixed the stray comma in the rules summary and the focus outline
  on #view.
- Leagues (`import_all_leagues`): no limit of eight; head-to-head leagues
  included (kind "h2h", standings from leagues-h2h); in leagues bigger than a
  page the page with the manager is fetched (page_standings) plus the top
  three; leagues with no standings yet come back with new=True. Tested on
  simulated FPL replies only: check the "Leagues:" line in the first run's log.
- iPhone home-screen app: the bottom bar hides while the keyboard is up
  (body.kb, via visualViewport) and the page is nudged when it closes; number
  boxes for bank and free transfers are now steppers. Needs checking on a phone.
- Button system: segmented controls are one track with the chosen option raised;
  primary 40px dark, secondary outlined, pills 30px; the club colour is used
  only for the current tab and sliders, so red and green keep their meaning.

## Changes in v6.42

- Team: two rows above the pitch (`teamRow1`: draft tabs, ⋯ draft menu, and
  FT and bank "From FPL", "What-if" or "After moves"; `teamRow2`: Pitch / List
  / Fixtures and the gameweek arrows with ⋯ for chip and shirt numbers, in
  `openPitchMenu`). The look-ahead slider moved into the solve bar as "Plan
  over" (`planOverSlider`, ctx "sq"); the summary adds the plan-window total.
  Fixtures view = `squadFixtureGrid` inline.
- Drafts: `nextDraftName()` uses the next unused letter; `openDraftMenu` to
  rename, duplicate or delete; delete is undoable (`deleteDraftWithUndo`,
  `actionToast` with an action button).
- Player sheet (`openPitchPlayer`): a bottom sheet (dialog.mini, `SHEET_MINI`)
  with shirt, fixture, projection, verdict and confidence, the outcome strip,
  one row of actions (Captain, Vice, Swap, Transfer, Details), inline swaps and
  a "Keep him in plans" switch; tapping outside closes it.
- Drag and drop (`DND`): hold a shirt about 0.4s (touch) or press and move
  (mouse); legal swaps (same rule as the sheet, `validXI`) light up; dropping
  calls lineupAction("swap") with an Undo toast. Scrolling is only blocked
  once a drag has started; a quick swipe still scrolls. Tested with synthetic
  touch events; worth a check on a phone.
- League table (`leagueTable`): one row per manager with rank movement (needs
  last_rank, now saved by the engine), chips as badges, points or six-week
  projection with the gap to you (`state.lgView`).
- Chips (`chipsCompact`): one foldable row per chip with a status (Use this
  week, Hold, Close call when two weeks are within 0.5, Used), a headline and a
  strip of gameweek cells coloured by value with a star on the best; the
  general explanation is in `openChipHelp`.

## Changes in v6.43

- Transfers (`moveDecision`, `decisionCard`): every move is judged three ways
  over the plan window: now (free, or with −4 when no free transfer is left),
  free next week (gain minus this week's part, minus the value of the free
  transfer it uses), or not at all (0, or the saved transfer's value for a
  free move). Labels: Do it now / Marginal / Save the transfer / Wait a week /
  Take the hit / Close call / Not worth it. Used on Home, the three decisions,
  drafted moves and hit weeks (`hitDecisions` replaces the old hit card).
  `savedFtValue()` is RULES.ftv, or 0 when five are already held (FT_CAP).
  `ftMeter()` shows banked transfers out of five. `openTransfersHelp()`.
- Verdicts rate the player only: the "in your plan to sell" branch is gone;
  `planSaleNote(p)` shows the draft's sale separately (player page and pitch
  sheet). Own players near the sell line get a "borderline" note.
- Solver: RULES.H follows the slider exactly (1-6, no minimum of 3); the plan
  header names the window ("1-week solve · GW11 only"); moving the slider
  clears a plan made for a different window. Risk (`RULES.risk`, `riskEp`):
  Safe = ep − 2 × blank chance (this week's simulations), Aggressive = ep +
  2 × chance of 10+ that week (haul_long), Balanced = ep (the tested default).
  Plan rows show each week's gain against rolling (best XI of the current
  squad that week) and, on roll weeks, the free transfers you'll have.
- Chips: info buttons (`chipInfoPills`) with the best week's gain; tapping
  opens `openChipSheet(k)` (what it does, gain each week, Use in GWx / solver
  picks / don't use). Owned chips come from FPL; toggles only behind "Correct
  this" (`state.chipEdit`).
- Outcome strip adds a legend line when a part is too narrow to label.
- Pitch sheet (dialog.psheet): plan note, quick minutes (reuses MINS and the
  data-minset handler, reopens the pitch sheet), "Custom mins" badges.
- Gestures: swipe a sheet down to close; swipe sideways on a player page to
  change tab; swipe the pitch to change gameweek. Transitions: sheets slide in
  and out (closeSheet waits 160ms; showSheet cancels a pending close), the page
  fades on tab change, swapped shirts glow, the toast slides; all off under
  prefers-reduced-motion.

## Changes in v6.44

- Fixed three style-name clashes introduced in v6.42-6.43: the league table
  rows are `.lgrow` (they reused `.lrow` from the Luck view, which broke its
  layout); the Prices and DEFCON bars are `.pbar2` (they reused `.pbar` from the
  player Stats percentile rows); drafted move rows are `.mvrow` (they reused
  `.mv`). Before adding a class, check it isn't already used in older CSS.
- Set pieces (`viewSetPieces`): By team / Takers (`state.spView`), filters All /
  Your teams / Taker changes (`state.spFilter`). Each card (`spCard`): set-piece
  threat and defence (team prof.att/def.setpiece: xG a game, rank), penalties
  (actual takers from t.sp.pens highlighted, FPL order as "FPL 1st"), corners
  (FPL order only), direct free kicks (shots plus FPL order), "yours" markers,
  and a warning when the most frequent penalty taker isn't FPL's first choice
  (`spChanged`). Takers list (`spTakers`) sortable by team, price or six-week
  projection. Explanation in `openSpHelp`.

## Changes in v6.45

- Fixtures views: Fixtures, Matches, Swings; More: Referees, Rotation. Old
  "scores" and "bookies" modes redirect to Matches.
- Matches (`viewMatches`, `matchCard`): one card per fixture with our model's
  win/draw/win (from f.mh/f.ma, model only) and the bookmakers' (f.book.ph/pd/
  pa) as two bars; "We agree" unless either win chance differs by 8 points or
  more, then "We differ" with a line; xG from both, clean sheets and the most
  likely score (one decimal) from the blended f.lh/f.la; tags One-sided (60%+),
  Open game (3+ goals), Tight game (2.3 or fewer); your players; kick-off;
  grouped by day; gameweek arrows (`state.mGw`), Your matches, sort by
  kick-off, goals or favourite. Help in `openMatchesHelp`. The bookmakers' bar
  is `.wbk` (`.bk` collapsed it through an older rule).
- Swings (`viewSwings`, `swingData`): Fixtures mode compares the model's
  expectation against the last N opponents with the next N fixtures (N = the
  look-ahead slider, 2-6), shows both sets as coloured opponent chips, splits
  Getting easier / Getting harder (0.15 xG or 5 points of clean-sheet chance),
  and says when it turns (first later week back across the past average).
  Form mode is the old Trends rows (teamForecast / teamForecastDef over N).
  Attack / Defence for both. A banner names your players on teams getting
  harder or easier (attackers by attack, defenders by defence). "More on
  form" opens the rest of the old Trends page (`openMoreForm`). Teams no
  longer has a Trends button; #future and teamView "trends" redirect here.

## Changes in v6.47

- Bug fixed: team profiles had not opened anywhere since v6.33, because the
  squad's outlook function reused the name `teamOutlook` (the team profile's).
  The squad one is now `squadOutlook`. Old versions of replaced functions are
  kept with an `Old` suffix (openTeamOld, viewTeamH2HOld, trackRecordHtmlOld,
  surpriseHtmlOld) and are unused.
- Team profile (`openTeam`): header with ratings and ranks, next five fixtures
  (A and D), tabs Overview / Attack / Defence / Players / Set pieces
  (`state.ttab`); Overview has the manager note, talisman card, form, stats,
  outlook; Attack and Defence have shot maps (shots for, shots against).
- Manager changes: `MANAGER_CHANGES` near the top of the v6.47 module, kept BY
  HAND: {t: team short name, out, inn (new manager or null), date, gw: first
  gameweek under the new manager}. Update it when a manager changes. Shows a
  "New manager" badge on tiles and profiles and "since the new manager" stats.
  Projections do not react to a manager change (to be tested first).
- Teams slider (`state.tWin`, `TWIN`): tiles and sorting use the last 3-10
  games' xG, or the season ratings. Its input id is `tmwin`; the shared
  `wkrange` handlers skip it so it never changes the look-ahead.
- Talismans (`talisman`): the available player with the biggest share_g +
  share_a; on profiles, tiles and the Players > Talismans view.
- Triple Captain for anyone (`tcAnyone`, `state.tcSrc`): best captain value
  per week across all outfield players (same measure as chipPlan), marked
  yours or "needs a transfer"; switch in the TC chip sheet; a line on the
  Captain tab when the best option isn't owned.
- Shot maps (`shotMapSvg`, `shotMapBlock`): engine exports each player's
  shots this season as p.shots = [[x, y, xg, outcome g/s/m/b, opponent id,
  penalty 0/1]] (SHOT_MAPS; x is distance from the goal line, y across the
  pitch, both 0-100). Team maps are built in the app (`teamShots`).
- Players views: Talismans, Leaders (npxG, xA, both, box touches per 90 with a
  minimum-minutes filter). Teams view: Expected table (`viewExpectedTable`).
- Visual head to head (mirrored bars in `visibleColour`s, meetings, next match
  card), track record (ring plus ✓/✗ rows), surprise runs (cards).
- (Removed in v6.70.) Player odds, collect-only (engine `fetch_sgo_props`, secret SGO_API_KEY,
  passed in update.yml): SportsGameOdds free tier, anytime scorer, assist and
  shot-on-target yes/no markets (oddIDs in SGO_ODDS), fair odds to chances,
  names matched within each match's two teams. Once a day within SCORER_DAYS
  of the gameweek; cache site/history/sgo_props.json, per-gameweek log
  site/history/sgo_history.json for the later accuracy test; p.bk = {g, a, s,
  n}; meta.sgo = coverage report (also printed as "SportsGameOdds: ..."). NOT
  used in projections. Tested only against simulated replies.

## Docs

- README.md is the project's front page (what FPL Lab is, features, model,
  accuracy, data, design) with screenshots in docs/screenshots/. The old
  setup README is now SETUP.md. Refresh the accuracy figures and screenshots
  when they change materially.

## Next tasks

1. Run the engine with full internet access and fix any source that fails.
2. Help Charles create the GitHub repository, add the workflow, set
   `FPL_TEAM_ID`, `FPL_LEAGUE_ID` (and optionally the `ODDS_API_KEY` secret),
   and turn on GitHub Pages (Source: GitHub Actions).
3. After three or four live gameweeks, read the live accuracy log and improve
   whatever it shows is weakest (minutes, goal involvements, or the style
   matchup).
4. Ideas parked for later: importing his FPL Review export on-device (keep it
   out of the public repo), and a free weekly message with the captain pick,
   transfer plan and price alerts.

## Changes in v6.48 (model 2026.12-a)

Charles asked for the errors to come down and the lead over FPL to grow, and
for every idea to be researched and tested first. Tests used a backtest
harness that re-runs the engine as of each deadline (GW4-14 this season, GW4-38
last season); its forecasts matched the saved pre-deadline ones (correlation
0.997), so the backtest is a fair stand-in for live use. Changes were judged on
the SAME player rows (the baseline's pool) so a change can't flatter itself by
shifting the pool, on both MAE and RMSE, and kept only if both seasons agree.

- **Minutes model (kept).** `minutes_model()` / `minutes_features()`: a
  multinomial logit for not playing / 1-59 / 60+ minutes given the player is
  available (injury flags still apply through `availability()`). Features: the
  old rule's weighted shares, started last game, starts in last 3, season start
  and play rates, sub appearances in last 3, run of zero-minute games, whether
  he was a starter before that run, flag just lifted, minutes last game, GK,
  FWD, games so far. `MINUTES_COEF` is fitted on both seasons (to GW14);
  expected minutes = p60 x 85.5 + p1 x 22.3. Out of sample (fitted on one
  season, scored on the other) it is well calibrated in every band; Brier for
  60+ 0.113 -> 0.099 (this season), 0.112 -> 0.096 (last). Points on the same
  rows: MAE 2.079 -> 2.059 and 2.040 -> 2.020; RMSE 2.882 -> 2.858 and 2.900 ->
  2.852. Players who started all of their last five play 60+ about 89-91% of
  the time and average about 81 minutes, which the old rule counted as 100% and
  90: that, not a model fault, is why the top forecasts were too high.
- **Team 990-minute cap switched off** (`TEAM_MINUTES_CAP = False`). With the
  minutes model it pulled every forecast down (bias about -0.10) and squeezed
  bigger squads more. MAE looked better WITH the cap only because forecasting
  low suits MAE (the best MAE forecast is the median, and FPL points are
  skewed); RMSE was the same or better without it and bias near zero. Don't
  chase MAE by shading forecasts down: the projections feed the optimiser and
  captaincy, which need unbiased expected points. Forecasts of 5+ were +0.60
  and +0.80 too high before; now +0.27 and +0.09.
- **Scaling down the highest forecasts (rejected).** A threshold-and-slope
  shrink fitted on one season made the other slightly worse in all six tests.
- **Retune with 14 gameweeks (no change).** GOAL_BLEND 0.15/0.35, TEAM_DECAY
  0.92/0.97, DECAY 0.88/0.95, STYLE_WEIGHT 0/1, SHARE_PRIOR_WEIGHT 3/8,
  TEAM_PRIOR_MATCHES 2/6: every one within 0.002 MAE of the current setting on
  both seasons. Style matchup at 0 had no effect on error but slightly worse
  captains, so it stays. FPL blend: lab_tuning now picks 5% on a tie at the
  third decimal (1.773 both); harmless.
- `site/history/backtest_2025-2026.json` was regenerated with the new model,
  using minutes coefficients fitted on THIS season only, so last season's
  figures stay out of sample: MAE 1.962 vs FPL 2.217, 35/35 weeks, captain 7.43
  vs 5.09. This season to GW14 (in the run): 2.011 vs 2.251, 11/11, captain
  7.73 vs 4.45. Refit MINUTES_COEF at the end of the season (lab script logic is
  in this note; refit only on finished gameweeks).
- Research notes: FPL Review's article comparing models with a simulated
  "perfect" model (2022/23, GW1-21) put the perfect model's MAE at about 1.96
  and the best models within a few hundredths of it, so most remaining error is
  luck; expect small gains from here. Its xMins uses injury news, role security
  and press-conference checks, with human overrides. Onside Arena publishes
  graded forecasts against FPL's ep_next (60+ minute players only, so not
  comparable with our numbers). (Out of date since Dec 2026: FPL Bench
  now scores Solio, FPL Review and others every week, see v6.70.)
- App: APP_VERSION 6.48, What's new line, "Minutes, news and rotation" in How
  the projections work.

## Changes in v6.49 (public site: everyone loads their own team)

The site is public, so **no personal data is published**. `main()` strips
`my`, `leagues` and `rivals` from data.json after the owner's deadline
notification (FPL_TEAM_ID now only feeds that; FPL_LEAGUE_ID is unused), and
live.py no longer writes anyone's team (`--private` for local testing only).

- **Proxy** (`worker/src/index.js`, `worker/wrangler.toml`, deployed by
  `.github/workflows/worker.yml` with secrets CLOUDFLARE_API_TOKEN and
  CLOUDFLARE_ACCOUNT_ID): a Cloudflare Worker that relays only entry, history,
  transfers, picks and league standings (`ALLOWED` regexes; page_standings is
  the only query kept), caches each reply 5 minutes at the edge, and answers
  only `ALLOWED_ORIGINS` plus localhost. `/api/<path>` for one page,
  `/batch?p=..&p=..` for up to 16 (the free plan's 50-subrequest limit: each
  item can use a cache read, a fetch and a cache write). The engine writes the
  Worker's address from the FPL_PROXY_URL variable into `meta.proxy`; a
  device can override it with localStorage `fpllab.proxy.v1`.
- **App** (module "v6.49: your own team" before the boot code): `openConnect`
  (ID or pasted Points address, confirm "Is this your team?", then load),
  `importMine` (about six requests), JS ports of team_from_api
  (`teamFromApi`), selling_prices (`sellingPricesJs`), season_audit
  (`seasonAuditJs`), decisions_vs_luck (`decisionsVsLuckJs`),
  import_all_leagues (`loadLeaguesJs`: standings for every league at once;
  each league's managers only when it's opened, `loadLeagueEntries`), and
  live.py's auto-subs and captain rule (`liveMine`, applied to live.json, which
  now carries `tdone` per team and provisional bonus `b`). Saved in
  `fpllab.myid.v1` and `fpllab.mydata.v1`; `attachMine()` puts them into the
  data before `prep()`, so the rest of the app still reads D.my, D.leagues and
  D.rivals. Refreshed in the background when older than an hour or the
  gameweek changes (`refreshMineIfStale`). Settings page: `myTeamPanel`
  (refresh, change ID, forget). Squad sync now also checks the team ID
  (`syncMyTeam`, state.squad.syncedId).
- **Engine export** `season_hist` (`season_history()`): every player's points
  and price by gameweek and this season's backtest projection by gameweek
  (arrays from GW1), which the device needs for selling prices, the season
  review and decisions vs luck. About 20 KB compressed.
- **About page** (`#about`, `viewAbout`): what it is, not affiliated with the
  Premier League, no guarantees and not betting advice, privacy (no accounts,
  cookies, tracking or ads; ID on the device; what the relay does), data
  credits and licences, link to GitHub issues. Linked from the foot of Home
  (`aboutLink`) and the settings page.
- Setup text that told the reader to edit GitHub settings is rewritten for
  visitors. Archivo is self-hosted (`site/fonts/`, SIL OFL) so no visitor
  request goes to Google. Meta description and Open Graph tags added.
- Workflows: optional `SITE_URL` variable (custom domain) for notifications and
  the live workflow; SETUP.md has the Worker and custom-domain steps.
- Tested against a local copy of the Worker with simulated FPL replies (ID
  lookup, wrong ID, pasted address, four leagues including a 200-manager
  league, a new league and head-to-head, season review, reload, forget) and
  ~280 automated taps with no errors. **Not yet tested against the real FPL
  API through Cloudflare**: on the first live run, load a real ID and check
  the bank, free transfers, chips and selling prices against the FPL site.

## Changes in v6.50

- Share links: `shareBtn(kind, id)` on player and team pages (data-share
  "p:ID" or "t:ID"); `shareThing` uses the phone's share sheet, else copies
  the link. `?p=ID#players` or `?t=ID#teams` opens that page on load
  (`openSharedLink`, which also tidies the address); the boot code no longer
  sends shared links to Home, and the first-visit guide waits.
- After loading a team, `connectLoad` goes to Home and opens `welcomeSheet(my)`:
  free transfers, bank, chips left and `threeDecisions()`, with Done and Plan
  transfers.
- Social preview: `site/og.png` (1200x630, made with Playwright from an HTML
  card in Archivo), absolute `og:image` and `twitter:card` tags. With a custom
  domain, change those addresses (SETUP.md).
- Worker rate limit: `[[ratelimits]]` binding `LIMITER` in wrangler.toml, 60
  requests a minute per IP (CF-Connecting-IP), `/health` exempt; 429 with CORS
  headers and Retry-After; the request goes through if the limiter fails or
  the binding is missing. App message: "Too many requests just now".
- Optional cookie-free visit counts: repository variable `CF_BEACON_TOKEN` ->
  `meta.beacon` -> `loadBeacon()` adds Cloudflare's Web Analytics script (never
  on localhost). The About page's privacy line changes only when it's on.
- Service worker cache fpl-lab-v3.
- **Deployed 8 Dec 2026**: the Worker is live at
  https://fpl-lab-proxy.fpl-lab.workers.dev (Cloudflare account subdomain
  `fpl-lab`), deployed with wrangler from a Claude Code session. The app uses
  it by default (`DEFAULT_PROXY`); `meta.proxy` (FPL_PROXY_URL) or localStorage
  override it. Checked against the real FPL API: /health, 403 for other sites,
  404 for other paths, and a real public team (ID 1) loaded in full (squad,
  bank, free transfers, chips, selling prices, season review, 16 leagues) with
  no errors. For worker.yml to redeploy on changes, add the repository secrets
  CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID (until then it skips).

## Changes in v6.51 (AI connector)

- `mcp/` (Cloudflare Worker `fpl-lab-mcp`, live at
  https://fpl-lab-mcp.fpl-lab.workers.dev/mcp): a remote MCP server, Streamable
  HTTP with plain JSON replies (no event stream, no sessions, no login), JSON-RPC
  batches allowed, protocol versions 2025-06-18 / 2025-03-26 / 2024-11-05. Seven
  read-only tools: gameweek_overview, find_players, player_details,
  compare_players, captain_picks (optionally from a team ID), fixture_run and
  my_team (FPL entry, history, transfers and every gameweek's picks, cached 5
  minutes; free transfers and selling prices ported from teamFromApi and
  sellingPricesJs; best XI with a legal formation; best single transfers judged
  by the change in the best XI's points each week, captain doubled, within
  selling price + bank and the three-per-club rule). Errors come back as
  isError results with a plain message.
- Engine `mcp_export()` writes `site/mcp.json` after data.json (about 0.7 MB:
  players' projections, haul/blank, minutes, season stats, price history `ph`,
  and the summary, reasons and breakdown only for players with ep6 >= 2.5;
  teams; fixtures with bookmakers' chances; accuracy). A failure there never
  stops the run. Kept small because the free plan allows 10 ms of CPU per
  request; the Worker keeps the parsed data in memory for 10 minutes.
- About page: "Use FPL Lab in Claude or ChatGPT" with the address and a copy
  button (`data-copy`, `MCP_URL`). worker.yml deploys mcp/ too.
- Tested locally with the real Worker code, the live mcp.json shape and real
  FPL replies through the relay: every tool, unknown player, wrong team ID,
  notifications (202) and GET (405).

## Changes in v6.52 (fpllab.co.uk, 9 Dec 2026)

- The site is live at **https://fpllab.co.uk**. GitHub Pages still builds and
  hosts it; the Cloudflare Worker `site-worker/` (`fpl-lab-site`) relays
  `fpllab.co.uk/<path>` to `vantage-tv.github.io/fpl-lab/<path>` (edge cache 5
  minutes; data.json, live.json, mcp.json and sw.js always fresh) and redirects
  www and workers.dev to the main domain. Domains are Workers custom domains,
  so Cloudflare made the DNS records and certificates; the Pages custom-domain
  setting is NOT used (the token has no DNS permission and doesn't need it).
- Relay `api.fpllab.co.uk`, connector `mcp.fpllab.co.uk` (reads
  https://fpllab.co.uk/mcp.json). The old workers.dev addresses still work.
- index.html: canonical link, og/twitter addresses on fpllab.co.uk, and a tiny
  head script that sends github.io visitors to fpllab.co.uk unless they have
  `fpllab.*` settings saved there (local storage is per address; Settings has
  export and import). Workflow SITE_URL fallbacks are https://fpllab.co.uk/.
  worker.yml deploys site-worker/ too. Service worker cache fpl-lab-v5.
- Cloudflare Web Analytics is on automatically for the zone: the edge adds its
  beacon script to every page served at fpllab.co.uk. `CF_AUTO_BEACON` (host is
  fpllab.co.uk) stops `loadBeacon()` adding a second one and makes the About
  page's privacy line mention the cookie-free visit counts. Figures are in
  Cloudflare > Analytics & Logs > Web Analytics.

## Changes in v6.53 (free transfers, 9 Dec 2026)

Tester feedback: free transfers wrong after loading a team. Two causes.

- **Bug fixed (late joiners).** The count started at GW1, so a team whose first
  gameweek was later got 2 free transfers for its second gameweek instead of 1.
  Now the manager's first history row starts the count (`teamFromApi`, the
  connector's `managerTeam`, the engine's `team_from_api`). Checked on real
  teams: late joiners who made extra transfers in their second gameweek paid
  for all but one (2 for −4, 3 for −8, 10 for −36).
- **Can't be fixed automatically.** FPL shows free transfers only to the
  logged-in manager, and hides transfers made for the coming gameweek from
  everyone until the deadline (none of the top 40 managers in a big league
  showed a GW15 transfer three days before it). So anyone who has already made
  this week's moves sees the number, squad and bank from before them until the
  deadline passes. The app says so: `ftNote()` on the welcome sheet, a "check"
  (or "set by you") link in the team header, "Why?" in Rules, all opening
  `openFtFix()` with a 0-5 picker (`data-ftset`) and the worked-out figure.
  A correction lasts until the next import for a later gameweek (syncMyTeam
  only overwrites when D.my.gw moves on). The connector's my_team adds the
  same caveat. Service worker cache fpl-lab-v6.
- Parked (owner's decision, 9 Dec 2026): reading free transfers automatically.
  Every route needs the manager's own FPL login. Signing in through FPL Lab
  was ruled out (passwords, bot protection, FPL terms, the About page's
  promise). If it comes back: a desktop bookmarklet run on the logged-in FPL
  site (untested; needs a real account), or a browser extension.

## Changes in v6.54 (loading a team, 9 Dec 2026)

- Connect sheet: one main button at a time (`CONNECT_FOOT`, `connectReset`).
  Before the lookup the footer is Cancel / Find my team; once the team is found
  it becomes Not my team / **Load my team** (focused), and editing the ID puts
  it back. The in-body Yes/No buttons are gone (testers pressed the footer's
  "Find my team" again and nothing happened). The button shows "Loading…".
- Free transfers are confirmed once per gameweek before planning
  (`ftCheckCard`, `ftChecked`, `ftConfirm`, localStorage `fpllab.ftok.v1` =
  "teamId:GW"). The welcome sheet opens with "First, check your free
  transfers" (0-5 picker preselected with the worked-out figure, "N is
  right"); its Plan transfers button (`data-welcomeplan`) won't leave until
  that's done (scrolls to the card, nudges it, toast). The Squad Team page
  shows "Check your free transfers before planning" until confirmed. Picking a
  number anywhere counts as confirming. Classes `.ftcheck` / `.ftokrow`
  (`.ftrow` was already the form table's).

## Changes in v6.55 (teaching, settings, accuracy, about)

- First-visit guide: the fourth card is "Now load your team" (Your FPL ID, no
  password) with Look around first / Load my team (`data-connect`); with a team
  already loaded it stays "You're all set".
- Contextual tips (`TIPS`, `placeTip(name)`, `TIP_STORE` = fpllab.tips.v1): one
  short `.ctip` under the page title the first time each of Players, Fixtures,
  Captain, Teams and Squad is opened, only after the guide has been seen; "Got
  it" (`data-tipok`) dismisses; "Show the tips again" in Settings
  (`data-tipsreset`).
- What's new: hidden on a first visit (`FIRST_VISIT`, read at load from
  fpllab.guide.v1; the version is still stored), otherwise one line
  (`.whatsnew.one`) with the first WHATS_NEW item.
- The gear opens `#settings` (`viewSettings`): your team, Learn (How accurate,
  Quick guide, What's new, tips), Glossary, Appearance (colour, whole-app
  views), Your data (backup), About, Version, each long part in a fold
  (`fold(key, title, sub, body)`). `#model` is now the accuracy page.
- Accuracy page (`accuracyHero`): one headline, then a square per gameweek
  (won/lost against FPL) for the live log, this season's re-run and last
  season's re-run, tiles with paired bars (typical miss, captain points a week,
  top 10 picks), "Why it's more accurate" and "The honest part". Everything
  else (live log, backtest, captains, positions, calibration, misses, lab
  model, how it works, sources) sits in folds under "The detail". Counting
  rule: the live weeks overlap this season's re-run, so the headline counts the
  two re-runs (each gameweek once) and names the live weeks separately.
- Engine: `accuracy_prev` now carries `weeks` (gw, mae, mae_fpl) so last
  season's strip can be drawn; it appears after the next data run.
- About (`viewAbout`): a two-line lead, a link to the accuracy page, then folds
  (independent, no guarantees, privacy, use in Claude or ChatGPT, data and
  licences) and a problems-or-ideas link. Word counts: Settings ~190 (was
  ~3,900), About ~140 (was ~580).
- New classes: .ctip, .sethead, .setgroup, .setrow, .linkrow, .aboutlead,
  .acchero, .accbig, .accstrip, .acctiles, .acctile, .accbar, .accwhy.
  Service worker cache fpl-lab-v8. Tested with ~250 phone taps (team loaded)
  and ~200 desktop taps, no errors.

## Changes in v6.56 (first visit ends with loading your team)

- The first-visit guide's last card holds the ID form itself (`connectForm()`
  and `wireConnect()`, shared with `openConnect`), with a Back link and the
  footer Look around first / Find my team (`GUIDE_FOOT`). After the team is
  found the footer becomes Not my team / Load my team as in v6.54; Not my team
  goes back to `GUIDE_FOOT` (footer marked `data-introfoot`; NOT data-guide,
  which the guide's click handler would catch). Loading goes to Home and the
  welcome sheet with the free-transfer check. The ID help adds the FPL app
  route (Points, share, copy the link). Returning visitors see no guide;
  "Look around first" leaves the Home card "Load your FPL team".
  Service worker cache fpl-lab-v9.

## Changes in v6.57 (Forget my team)

- Bug fixed: "Forget my team" removed only the FPL link (myid, mydata,
  league), so the squad saved on the device (players, bank, free transfers,
  chips) kept Home, Captain and Squad running on the old team. `forgetMine()`
  now clears every store in `TEAM_STORES()` (myid, mydata, league, squad,
  plans and the old rules store, selling prices, the free-transfer check) and
  resets state.squad, the drafts (PLANS/ACTIVE/RULES), PAID and solver
  results. Settings, watchlist, custom minutes, tips and the device's forecast
  record stay. A confirm sheet comes first (`openForget`, `data-myforgetgo`,
  `.primary.danger`). When adding a new store tied to the user's team, add it
  to TEAM_STORES. Service worker cache fpl-lab-v10.
- Loading a different team ID (`connectLoad`, previous `myId()` differs) calls
  `resetTeamWork()` (drafts and selling prices) after the import succeeds;
  reloading the same ID keeps the drafts.
- Engine: every `pd.Timedelta(days=/hours=/minutes=)` is now
  `pd.Timedelta(n, unit=...)`. With NumPy 2.5 the keyword form raises a
  DeprecationWarning inside pandas ("generic" timedelta unit) that a future
  NumPy turns into an error, which would stop the data runs. Checked with
  warnings as errors; same backtest figures.
- Workflows: `deploy-pages` gets one automatic retry after 60 seconds
  (`continue-on-error`, `deployment_retry`) in update.yml and live.yml. On 9
  Dec 2026 GitHub's artifact service failed once and the site stayed a run
  behind; re-running a failed job doesn't help (two "github-pages" artifacts),
  so start a fresh run instead.

## App icon (9 Dec 2026)

- New icon: the header wordmark "FPL / Lab" (Archivo 900, width 62, line
  height 0.84) in ink #0F1A2B on #F4F5F7, the app's light colours. Rendered
  with Playwright from the self-hosted font at 1024px, then scaled:
  apple-touch-icon.png (180), icon-192.png, icon-512.png,
  icon-maskable-512.png (smaller wordmark inside the round safe zone),
  favicon-32.png and favicon-48.png (new `<link rel="icon">`). Service worker
  cache fpl-lab-v11. iPhones keep the old home-screen icon until the app is
  removed and added again.
- Fixtures tip rewritten: the Fixtures grid has no signal bars since v6.37
  (boxes with opponent, H/A and goals expected or clean-sheet chance). Signal
  bars remain on player rows (`gradeChips`), player pages and Model vs FPL;
  the guide's first card now says they sit beside every player.

## Changes in v6.58 (add to home screen)

- `A2HS` (ios, android, phone, standalone, prompt): nothing shows once the
  app runs from the home screen (display-mode standalone or
  navigator.standalone). Android keeps Chrome's `beforeinstallprompt` so
  "Install FPL Lab" / "Install now" (`data-a2install`) can open the real
  prompt; otherwise the menu steps (`a2hsSteps`, iPhone, Android, or all three
  on a computer). The one-tap Android prompt could not be tested in an
  emulator; the manual steps always show.
- Where: a guide card "Add it to your home screen" before the load-your-team
  card, phones only (5 cards there, 4 elsewhere), with steps folding out in
  place; a Home card from the second visit (`a2hsHome`, after the content,
  before the About link) that opens `openA2hs`, whose "Don't remind me"
  (`data-a2hide`) hides it for good (fpllab.a2hs.v1 = hide; "done" after an
  install); a Settings row under Learn whenever not installed. Classes
  `.a2icon`, `.a2steps`. Service worker cache fpl-lab-v12.
- Icon files renamed with a -v2 suffix (index.html, manifest.json, sw.js,
  README): Cloudflare sends images with max-age=14400 and iPhones keep the
  apple-touch-icon they saw before, so phones that had visited still showed
  the old icon. Copies of the new icon stay under the old names. Next time the
  icon changes, bump the suffix again (-v3). Service worker cache fpl-lab-v13.

## Changes in v6.59 (chips page, connector, quieter markers)

- Squad has four views: Team, Chips, Season, Rivals (`state.squadView` "chips",
  `viewChips`). Chips page: a banner for a chip worth playing this week (or the
  next best one), four tiles (`chipTile`, `chipCall`: Use now, Hold, Close call,
  Ends GWx, Worth it now, Used GWx with "Back GW20"), and a season planner grid
  (`chipGridHtml`: TC, BB and FH rows by gameweek to the half's deadline, star on
  the best week, hatched when used, D/B marks for doubles and blanks). The
  Wildcard is judged only "if played now" over the next six weeks; per-week
  Wildcard values were not added because shorter later windows aren't
  comparable. `ensureChipPlan()` wraps chipPlan.
- Chip page (`openChipSheet`, rewritten): one line on what it does, From my
  squad / Anyone for Triple Captain, a big gain with the week, gain-each-week
  bars, top three options (TC players, BB weeks with the bench, WC "N out, N in"),
  short pills, "Why this week?" (`openChipWhy`, the long text from `chipHtml`),
  solver pick / don't use, and one main button (`data-chipplan`, `planChip`):
  sets RULES.chips[k] to the week, widens the look-ahead to reach it, opens Team
  and solves. Wildcard and Free Hit say "Build my team".
- `chips_used` (name, gw) now comes from `teamFromApi` for "Used GWx".
- Team page: the Chips and wildcard fold is replaced by one link row (`.chlink`).
  Home's chip cards go to Squad > Chips.
- Settings: "Use FPL Lab in Claude or ChatGPT" group straight under Your FPL
  team, with the address, Copy and a "How to add it" fold (`.conng`). The About
  page fold stays.
- "yours" pills (`i.mine2`, `.spchip .yours`) replaced by a 7px dot in the app
  colour (`i.ydot`); team count badges (`i.mine`) are now a plain coloured
  number. Both explained in the colour key. Service worker cache fpl-lab-v14.

## Changes in v6.60 (chip lenses)

- Triple Captain sheet (`tcLensHtml`, `tcLensData`, `TC_LENS`): five lens cards that
  double as the switch (`data-tclens`, `state.tcLens`): FPL Lab pick (ep + 6 x haul,
  the same measure as the tile), Ceiling (chance of 10+, shown as "chance of 30+"
  because the armband triples it), Safest (ep x (1 - blank) - 6 x blank), Get ahead
  (haul x (1 - overall ownership)) and Top 500 (top-500 ownership, else overall).
  Works for From my squad (planned squad each week, `c.sqAt`) and Anyone. Each
  gameweek is a `<details class="tcwk">` with its top five: As TC (3 x ep), chance of
  30+ (`haulAt`: p.haul, then p.haul_long), ownership, a yours dot or "buy", and a
  "Plan it" button. Which week is open is kept in `state.chipOpen` (toggle listener).
  Honest limits, said on the page: blank chance exists only for the coming week
  (later weeks reuse it as a guide to the player); Get ahead uses all managers'
  ownership, not who will triple captain.
- Planning a TC week with a player you don't own (`planChip(k, g, pid)`) adds a
  buy-by rule for him by that week; the solver still chooses the captain (toast says so).
- Bench Boost (`bbLensHtml`, `state.bbLens`): Most points / Safest bench. Safest ranks
  weeks by how many of the four subs are likely to play (`playChance`: p60 plus the
  1-59 share implied by `mins`, times `av` for that week); a backup keeper shows near
  0%. Each week opens to the four subs.
- Free Hit (`fhLensHtml`, `fhLensData`, `state.fhLens`): Most points / Get ahead. Get
  ahead re-runs `optimiseSquad` with each player's points scaled by
  (1 - 0.6 x ownership), then reports real expected points, the average ownership of
  the XI and what it costs (cached in `c.fhDiff`, ~130 ms). The planner itself still
  builds the most-points Free Hit. chipPlan rows now keep `squad` and `total`;
  chipPlan returns `sqAt` and `budget`. Lens weights are judgement, not fitted.
- `rulesLine()` now starts with a capital letter. Service worker cache fpl-lab-v15.

## Crowd check (research, 11 Dec 2026)

- CrowdFPL (crowdfpl.com/experts) turns ~160 content creators' videos and posts into calls (captain, TC,
  transfer in/out, hold, avoid). It is NOT top-500 data, and the creators aren't elite (median overall rank
  of those with a linked team about 232k). Owner's decision: don't add it to the app; track whether it agrees
  with ours and rethink if their calls keep beating our projections.
- `engine/crowd_watch.py` runs after the engine in update.yml (never fails the run). Before each deadline it
  saves `research/crowd/gwN.json`: their top captain, TC, buy, sell, hold and avoid calls (player ids and
  support counts only; no reasons, links or creator names), our captain order, our projections for those
  players and a baseline (everyone we project 2+). It skips when their run_id is unchanged, and when their
  gameweek isn't our coming one. `report()` scores finished weeks from data.json season_hist and writes
  `research/crowd/report.md`: captain points (x2) head to head, and actual minus our projection for each group
  against the baseline. research/ is not part of the published site. Review after four to six gameweeks.

## Changes in v6.61 (model 2026.12-b, 12 Dec 2026)

Prompted by two reports: Haaland 6.4 v Chelsea with a reason saying "Acheampong: 1.80 xG against without him,
1.34 with him" although he's fit, and Konsa projected 4.2 (FPL 1.2) with 86% chance of 60+ minutes while Saliba
is fit again. Every change was backtested on both seasons on the baseline's player rows (lab harness as in v6.48).

- **Missing-player text** (`absence_line`, used by `narratives`): the with/without sentence now checks FPL's
  status, chance of playing and news. Out: "X is out (news), and it shows: ...". Doubt: "X is a doubt (75%
  chance of playing): ...". Fit: "X is fit: Chelsea concede 1.34 xG a game with him (9 games), 1.80 without him
  (5)", with a low score so it is rarely the top "Why". Before, it said "Losing X has hurt" whatever his status.
  The projections never used the gap; only the text did.
- **Key-player effect in the numbers: built, tested, OFF** (`USE_KEY_PLAYERS`, `key_player_effects`,
  `key_player_q`, `key_player_factor`, `fixture_lambdas(..., gw=)`, `KEY_PLAYER_TEST`). Team xG for/against with
  and without its most important players, shrunk by games in each group (KEY_PLAYER_K) and capped, weighted by
  each player's chance of playing. Goal predictions improved this season (log-likelihood -1.4799 -> -1.4771) but got
  worse last season at every setting (K 4/8/16, cap 15/25%, "out only"), and points were slightly worse on both.
- **Returning regulars** (`returning_rivals`, `RETURN_P60_MULT = 0.93`, `RETURN_TEST`): a player coming back from an
  injury or doubt flag (last 8 GWs) who was a regular (1,800+ league minutes last season, or 70%+ starts in the 8
  games before his latest absence), has started at most 2 of the last 5, and played in his club's latest league or
  cup game threatens team-mates at his position (60+ chance 50%+) who made way for him (went off as he came on) or
  were left out when he started, in recent league or cup games. Their 60+ chance is multiplied by 0.93 (half the
  lost share goes to 1-59 minutes), and "In plain terms" adds "Minutes risk: Saliba is back from injury and
  competing for a place in defence." Same rows: MAE 2.0114 -> 2.0068 and 1.9644 -> 1.9625, RMSE 2.8189 -> 2.8184 and
  2.7986 -> 2.7985; 0.85 made last season's RMSE worse. Flagged players played 60+ 67% v 75% predicted this season
  (226 cases) but 73% v 75% last season (357), so the evidence is mostly this season's: watch it.
- **Cup and crowding minutes features: built, tested, OFF** (`USE_MINUTES_EXTRAS`, `minutes_extras`,
  `minutes_design`, `MINUTES_COEF_EXTRAS`). Latest cup/European game since the last league round and how crowded
  the position is. Better calibrated out of sample, but points were mixed (last season MAE worse, bias up) and it
  barely moved Konsa. Lifting returners from last season's minutes made out-of-sample predictions worse.
- **FPL gap check** (`fpl_gap_check`, `FPL_GAP = 2.5`): players more than 2.5 points from FPL's ep_next (either 2+)
  get a sentence in "In plain terms", a log line, `meta.fpl_gap`, and a (never failing) safety-check line. FPL's
  figure leans on recent points, so it's a prompt to check news and minutes, not proof.
- **Odds**: when The Odds API prices some matches, football-data.co.uk now fills the ones it missed (before, it was
  used only when the Odds API priced none: Man City v Chelsea GW15 had no odds, so it was model only). The log
  names unrecognised team names, events with no usable prices, and `meta.no_odds` lists coming-gameweek fixtures
  without odds (also a safety-check line).
- **Model version recorded**: MODEL_VERSION 2026.12-b; `write_snapshot` saves `model` in each gwN.json (older
  snapshots count as 2026.12-a) and `live_record` weeks carry it. The last-season backtest cache stores `model` and
  is re-run when it doesn't match. `site/history/backtest_2025-2026.json` was regenerated in the lab with minutes
  coefficients fitted on this season only, so last season stays out of sample: MAE 1.966 v FPL 2.222, 35/35 weeks,
  captain 7.43 v 5.03 (the old model with the same coefficients: 1.968; v6.48's file said 1.962 with its own fit).
- Narratives: the red-card sentences now appear only when those games really were 0.3+ xG worse (they could say
  "pushes the xG against up: 0.74 in those, 1.56 otherwise").
- App unchanged (numbers and text only).

## Changes in v6.62 (planner, 20 Dec 2026)

Charles: the solver suggested things nobody would do (upgrading the second keeper) and the plan was hard to
read. Every maths change was tested with a season replay (`research/planner/`, README there has the method
and the full table): 48 starting squads per season, the planner solving each week with projections as of
that deadline, week-one moves made, ACTUAL points scored (auto-subs, vice rule); chips off; paired by squad.

- **Bench weights** (`BENCH_GK`, `BENCH_SLOTS` before `buildLP`): the backup keeper counts 3% of his points
  (starting keepers missed 2.0% / 5.2% of weeks; the backup came on 2.7% of simulated weeks), and outfield subs
  by bench order 27% / 8% / 1% (measured 27.2% / 7.7% / 0.5%). Order is modelled with continuous `h_i_t_k`
  variables (sum over the k best bench players, objective weight W[k-1] − W[k]); Bench Boost weeks count the
  bench in full, Free Hit weeks use the FH squad. Replay: +7.2 ± 3.0 / +7.3 ± 4.0 against keeper-only.
- **Week-one check** (`MIN_EDGE = 1.0`): `solveExact` solves again with no week-one buys (`noBuyAt0`); the plan
  makes moves only if it beats that by 1 point over the window, else the save plan is returned. Both plans
  carry `.edge` and `.alt` ("Save the transfer instead" / "Make the moves anyway" swaps them, `picked: "user"`).
  Skipped for Wildcard and Free Hit weeks. Replay +17.0 ± 5.6 last season, −1.6 ± 2.3 this season.
- **Per-move minimum** (`MIN_MOVE = 2.0`, `FUND_OK`, `MOVE_ROUNDS = 4`): each week-one move must add 2 points to
  the whole team over the window on its own (`moveImpact`, leave-one-out on the plan squads); smaller buys are
  blocked (`blockAt0`) and the plan re-solved, up to 4 rounds. Exempt: forced buy-by moves and funding moves (a
  loss on its own when there are 2+ moves). Blocked moves show as "Too small to use a transfer on this week"
  (`res.skipped`). Replay on top of the above: +18.6 ± 4.8 last season (34 of 48 teams better; about ± 9 with gameweeks resampled, see v6.64), −0.9 this season.
  This is what stops keeper-for-keeper swaps (Dubravka → Tzolakis +0.7); a keeper ban was rejected (about −6).
- **Rejected in the replay**: a cost on every transfer (−11.0), other solvers' weekly saved-transfer value
  (−9.9), the 0.5 / 2-point week-one bars, 1 / 1.5 / 3-point move minimums, and capping week-one transfers after
  blocking small moves (−5.0: it wastes free transfers). All together v the old planner: +4.9 ± 2.9 this season
  (11 GWs; few teams piled up transfers) and +29.2 ± 7.2 last season (about ± 16 with gameweeks
  resampled, see v6.64). Solves take about 2-12 s on a desktop.
- **Display** (replaced by the page in v6.78; `moveRole`, `benchLine` and `SUB_RATE` are still used) (module "v6.62: the plan, this week first", `planTimeline`): `weekOneCard` leads (Make this
  transfer / Make these N transfers / Save your transfer / Play your Wildcard or Free Hit) with the edge against
  waiting a week; one `moveCard` per move with its real gain to the team ("to your team"), weekly gain bars, a
  label from `moveLabel` (Worth doing 2+, Small, Pays for another move), `moveRole` text (keepers: "X takes over
  in goal from Y, who becomes your backup"; bench buys: "would be your 2nd sub, who comes on about 1 week in
  13", from `SUB_RATE`, plus the weeks he starts), and `benchLine` (bench order; names the dead spot when the
  3rd sub projects under 1 point: upgrading him only pays before a Bench Boost or if he'd be first sub). Later
  weeks sit in a fold ("Provisional"), each move with its real gain; keeper rotation is described as "X starts in
  goal (better fixture)". The Stress test button is gone.
- **How sure** (`startSure`, `SURE_ID`): after a solve, 8 re-runs with each projection shaken up (the old stress test's noise, about ±14% typical; pool 14, 5 s, gap 0.01,
  `noRoll`) count how often each week-one buy is made: holds up 75%+, depends on the numbers 40%+, else fragile.
  Updates `[data-surefor]` in place as each run finishes. A new solve cancels it.
- **Not this move** (`openNotMove`, `notMoveAct`, `undoNotMove`, `NM_UNDO`): Keep the seller, Don't buy the
  buyer, or (keeper moves) Leave my keepers alone; it becomes a draft rule, re-solves, and offers Undo.
- `moveDecision` (Home, three decisions, drafted moves, hit weeks) now judges moves by `teamDiff` on the draft's
  squad each week (whole-team gain), falling back to the two players' difference only without a full squad.
- The solve button shows progress ("Checking small moves (2)…", "Comparing with saving the transfer…").
- APP_VERSION 6.62, What's new line, glossary "solver" entry. Service worker cache fpl-lab-v16.

## Changes in v6.63 (solve from the pitch's gameweek, 23 Dec 2026)

Charles asked for the solver to work from the week the planner is on, so he can plan one week at a time.

- **Start week** (`planStart()` = state.pitchGw, `startPoint(s)`): Solve starts from the gameweek on the pitch. For a
  later week the squad, bank and free transfers are the draft's as it stands before that week (`draftSquadAt(s-1)`,
  `draftState().weeks`: bank after week s-1, `ftBefore` of week s); no moves drafted before it means those transfers
  were saved. The button reads "Solve from GW18", with a line saying what it starts from and "Solve from GW17
  instead" (`data-solvefrom`). Chip plans (`planChip`) reset the pitch to the first week. Over budget before the
  start week: a toast, no solve.
- `solveExact(..., {start: s})`: epAt / capAt / rules / chips are offset (a chip fixed before the start week is left
  out; buy-by and sell-by rules already due apply from the first week); the Lab captain score is used only when s = 0.
  `readPlan(..., off)` gives steps ABSOLUTE week indexes (`st.t`); results carry `start`, `sq0`, `bank0`, `ft0`, which
  How sure (`startSure`), Other plans and Not this move reuse. Week checks (MIN_EDGE, MIN_MOVE) apply to the start week.
- **Past the six main weeks**: a window from GW18 runs to GW23 using each player's `ep_long` (same model, as if fit;
  0 for players without it). Helpers `EPW(p, i)`, `GWW(i)` (gameweek number from LONG), `bxi(sq, i)` (bestXI with
  EPW beyond GWS) are used across the plan module, `riskEp` and `planBase(H, s, ids)` / `planBaseOf(res)`.
- **Draft moves**: "Put on my pitch" keeps the draft's moves before the start week, replaces the rest, marks the
  plan's moves `src: "plan"`, leaves off moves after the pitch's last week (toast says so) and keeps the pitch on the
  start week. `draftRules(s)` ignores `src: "plan"` moves (a new solve may change them; this also stops a "Not this
  move" ban clashing with a plan move already on the pitch) and moves before s; editing a plan move on the pitch
  (`addDraftMove`) makes it the user's own. Moves for weeks no longer in GWS are ignored (they used to become t = 0).
- Card: `startLine(res)` ("Starts from Draft A with Rogers → B.Fernandes done first: 5 free transfers and £0.5m in the
  bank for GW18"); one risk-of-waiting sentence for a later decision week instead of a box on every move; RULES.result
  stores `s` (plan sale notes and Compare drafts use it); Other plans labels the right week and shows 0.0 not −0.0.
- Bug caught in testing: a `const s0` inside startSure's loop shadowed the start week, so every re-run threw and
  How sure read 0 of 8. Watch for shadowed names when adding variables to long functions.
- Not replayed: the season replay tested week-one decisions; planning from a later week uses the same solver and
  checks on projections a week further out, which are less certain (the card says so).
- APP_VERSION 6.63, What's new line, glossary "solver" entry. Service worker cache fpl-lab-v17.

## Changes in v6.64 (24 Dec 2026, model 2026.12-c)

Charles asked for a full review of the app (54 findings, plus seven for the planner), then for everything in it to be
built. v6.63 was never published on its own: it goes out as part of this release. The names below are where to look;
the evidence for each decision is with it.

**Rules that are easy to break**

- One plan, one answer: Home (`planNow`, `captainNow`), the strip above the pitch and the plan card all read the solved
  plan while `resultLive()`. `rememberResult` stores what Home needs (cap, ft, late); add to it, don't work it out again.
- One chip order: every chip week shown comes from `chipOrder(c).pick` (Chips page, chip sheets, Squad link, Home), or
  from `chipFixed(k)` when the draft has set the week.
- `guardPlan()` also drops a plan that starts in a locked gameweek.
- The service worker never answers data.json or live.json; the app keeps its own copy (`fpllab-data`) and says so when
  it falls back to it. A failed check sets DATA_AT = 0 so the next tick tries again.
- Phone emulation widens the window to fit, so test for sideways scrolling against the width you asked for.
- Transfer out opens on that gameweek's projected points (v6.66); "To team" is points added to the whole team (`teamDiff`), "Value" the pick-score order.

### Model 2026.12-c

- **Defenders' DEFCON** (`fix_defender_defcon`, called in `build_history`): adds up clearances, blocks, interceptions and tackles, because the 2025/26 files also counted recoveries for GW2-10 (811 rows, 269 wrongly at 10+). `points_check` logs rows whose parts don't add up to FPL's points (double gameweeks skipped). Last season MAE 1.966 -> 1.947, defender bias +0.21 -> +0.05; this season -0.002.
- **Penalties** (`penalty_shares`, `pen_weight`, `PEN_PASS_DOWN`): passed down FPL's order for each gameweek from that week's availability; the rest is split by share of team xG; same rule in `simulate_fixture`. A taker who has been out counts at his usual minutes once he's back (5+ starts). Hands out 21 penalty xG over GW4-16, not 13 (23 taken). Squared error within noise, MAE slightly worse (+0.002, +0.006): kept because it fixes a mistake.
- Both together in the planner replay: -0.2 +/- 5.6 this season, +48.9 +/- 20.3 last season (research/planner/README.md).
- **Assist factor in expected points: tested, OFF** (`ASSIST_FACTOR_IN_POINTS`). Squared error and forward bias improved in both seasons, MAE got worse, replay -6.5 +/- 4.5 this season and +9.9 +/- 9.8 last. Worth another look with more gameweeks.
- **Simulations** (`BONUS_TABLE`, `ASSIST_FACTOR`, `SIM_TEST`, exported as `meta.sim_test`): bonus goes to the games that earn it, and FPL's extra assists (forwards 1.43x) count here only. With settings from the other season, haul chance 3.3% -> 4.5% (5.2% happened) and 3.1% -> 4.3% (5.2%); haul log loss better by 0.0088 and 0.0057; blank log loss +0.0012 (se 0.0014) and -0.0018 (se 0.0010). Players projected 4.5+: blank 35% -> 42%, 41% happened. Still low for keepers' hauls, a little high for forwards' blanks. Tag cut-offs refitted in the app.
- **Heavier card costs: rejected** (MAE better, squared error worse in both seasons).
- **Last season's backtest** (`backtest_last_season`, `MINUTES_COEF_THIS_SEASON`): always uses minutes settings fitted on this season only, and loads last season's cup matches; reruns by itself when MODEL_VERSION changes. MAE 1.953 v FPL 2.221, 35 of 35 weeks, captain 7.34 v 5.17 (tied picks share points). When MINUTES_COEF is refitted, refit MINUTES_COEF_THIS_SEASON too.
- `meta.later` (`LATER_SHARE`): share of the projection delivered by weeks ahead: 1.01, 0.95, 0.92, 0.89, 0.88, 0.86. Information only.

Outcome tags moved with it: Ceiling haul 14%+ and blank under 38%; Boom or bust blank 48%+; Safe floor blank 26% or less.

### Engine and data checks

- **Downloads and checks**: `_read` tries 4 times (READ_PAUSES); only a 404 or an empty file is "missing", anything else raises `DataUnavailable`. `overlay_api` stores `ds.deadlines`, `ds.fpl_next`, `ds.fixtures_live` and adds coming matches our source lacks. `data_checks(ds, gws)` (STATS_GRACE_H = 36, MIN_CLUB_PLAYERS = 9) and `projection_shift` (warning only, SHIFT_WARN = 0.25) feed `sanity_checks`. `main()` checks BEFORE write_snapshot, run_changes and deadline_reminder.
- **Suspensions**: `news_date`, `availability(p, gw_dates, gws, club_days)`: out until the date in the news, by his club's own match days. 50 changed player-weeks over two seasons, nobody played.
- **Past clubs**: `match_clubs` and `build_history(..., clubs=)`: matches before a move count for the old club; toss-ups are left as they were.
- **Odds**: `over_chance`, `goals_from_line`, `implied_goals`, `fill_totals`: any goals line, or result odds alone with the model's total. `fill_last_season_odds` adds last season's closing odds to the saved backtest. BOOK_START = 0.5; `fit_book_weight` needs both seasons to beat 0.5 (details in meta.odds.fit). Not yet run on real odds.
- **Accuracy**: `simple_average` (AVG_PULL = 3), `extra_scores`, `last_season_scores`. Weekly fields mae_avg, rmse, rmse_fpl, rmse_avg, rank, rank_fpl, rank_avg, cap_pts, cap_fpl_pts, cap_avg_pts; tied captain picks share points. With the 2026.12-c model, this season (GW4-16) MAE 2.017, FPL 2.241, simple average 1.983; RMSE 2.844 / 3.195 / 2.982; ranking 0.425 / 0.321 / 0.357; captain 7.62 / 5.35 / 4.88. Last season MAE 1.953 / 2.221 / 1.934; RMSE 2.792 / 3.152 / 2.942; ranking 0.471 / 0.336 / 0.385; captain 7.34 / 5.17 / 6.57. The simple average wins on MAE because low forecasts suit MAE; don't claim we beat it there.
- **lab_tuning**: rows are (season, *row); FPL weight only if at least 0.01 and 2 SE better (`w_tested`). Currently 0.
- **Player text**: `news_words`, `news_line` (summary starts with the news when status isn't "a"), `starts_line` (facts from the last 5, then a warning when p60 disagrees), one "main goal threat" a club (highest share_g among players who are fit or only a doubt, with 45+ expected minutes), `blend_words`, `a_an`. The DEFCON reason uses breakdown defcon / 2, which includes the chance he plays (dc_p assumes he does). No fpl_gap sentence for players who are out.
- **Season review**: `season_audit` and `decisions_vs_luck` ignore Free Hit moves and leave that week out; keep in step with seasonAuditJs and decisionsVsLuckJs.
- **status.json**: `status_export(data)` works from data.json alone (live.py --extras calls it); `deadline_times`; `meta.deadlines` = [{gw, at}], FPL's own when known, otherwise first kick-off minus 90 minutes.
- **Tests**: `python3 tests/test_engine.py` (42 tests, a few seconds, no internet). Run after any engine change.
- FPL status "n" (at the club but not available, for example against his parent club) is out this week and back on FPL's
  date; only "u" means he can't be picked. `SCORER_DAYS` = 2 (was 4) keeps The Odds API inside 500 requests a month.
- If the match source stops updating, the run still publishes, warns (safety checks and a GitHub annotation), and the page
  says which gameweeks aren't in the numbers.

### Running the site

- **Timer** (`timer/`, Worker `fpl-lab-timer`, cron every 5 minutes): `dataSlots`, `liveSlots`, `due`, `handled`, `problems`, `tell`, `tick`. Starts update.yml and live.yml through workflow_dispatch. Data slots (UTC): 02:05, 08:00, 18:00; hourly from 12h to 2h before a deadline, then 90 and 40 minutes before, and 60 after. Daily slots are dropped near a deadline, and nothing starts from 10 minutes before a deadline until 60 after (FPL is closed). Live slots: each quarter hour up to 150 minutes after a kick-off. No storage: a slot counts as done when status.json's `generated` is later than it, or GitHub lists a dispatched run since it. A missed data slot can start up to 3 hours late; only the latest slot counts; a failed run isn't retried; a cancelled one is started once more. Without status.json it runs about every 3 hours. ntfy alerts, at most one per problem every 4 hours (it asks ntfy what was already sent). Secrets: GITHUB_TOKEN (repository secret TIMER_GITHUB_TOKEN) and NTFY_TOPIC. Not yet run live. GitHub's own schedule stays as the backup and skips when the site's data is under 50 minutes old.
- **Why**: GitHub skipped or delayed most scheduled runs in Dec 2026; data was 21.5 hours old at GW13's deadline.
- **Workflows**: the `pages` concurrency group sits on the publishing jobs only and never cancels a running job. live.yml has a separate `check` job. `.github/check_site.py` runs before both publishes: index.html and data.json are required, the rest warn.
- **Live runs** publish the whole site folder, so `engine/live.py --extras site` rebuilds mcp.json (and status.json if the engine has `status_export(data)`) from data.json. Before this, every live run removed mcp.json (about 92 of 278 hours, 12 to 23 Dec).
- **site-worker**: page and data files are no-cache with 304 replies (the page has no ETag, so it relies on If-Modified-Since); X-Frame-Options and frame-ancestors block framing.
- **sw.js**: page and install files are fetched with no-cache. The solver has its own cache, `fpl-lab-solver-<fingerprint>`; when vendor/ changes, check_site.py prints the new name to use. App code must not go in vendor/. `fpllab-data` (last good data) is never cleared.
- **Connector 1.1.0**: spare copy of mcp.json in Cloudflare's cache for a day, plain errors, tools looked up with Object.hasOwn, honest track record wording.
- **crowd_watch**: scores every finished week, copes with a missing file in their run, keeps earlier calls. GW16 and GW17 have no transfer, hold or avoid calls saved ( look for “no transfer calls read” in the next run's log).
- **requirements.txt** is pinned to the versions from the 22 Dec run.
- **Tests**: `node tests/timer.test.mjs`, `node tests/connector.test.mjs` (a few seconds, no internet).
- FPL_TEAM_ID belongs in a secret: GitHub prints variables in the public log.
- `.github/workflows/tests.yml` runs all four test suites on every push that touches the code.

### Planner

- **Free transfers:** a Wildcard or Free Hit week keeps the count unchanged, with no extra one (`teamFromApi`, `team_from_api`, the connector's `managerTeam`, `buildLP`, `replayDraft`). Checked on 48 real histories, 649 team-weeks: the old rule was contradicted 4 times, the new one 0; 37 of 48 teams had too many. `ftCount()` is the only way to read `state.squad.ft` (null counts as 1, 0 stays 0).
- **`MYDATA_V`** (now 2): raise it when the import works something out differently and every saved team refreshes once. `correctStoredFt()` then fixes unconfirmed counts, asks again about confirmed ones and leaves user-set ones.
- **`replayDraft(R)`** replays drafted moves week by week (ids, n, ftBefore, left, hits, bank, chip, free, moves as indexes, plus `.bad`). `draftIdsAt`, `draftSquadAt`, `draftState`, `draftRules` and `movesLine` all use it and take an optional draft. Change a draft only through `draftChange(fn, msg)`: it prunes moves that no longer fit (`pruneMoves`), saves, and offers Undo (`undoDraftChange`).
- **Plan guard:** `planSig(R, s)` is what a plan was made from; `guardPlan()` runs in `saveRules()` and at the top of `viewMine()` and drops a plan that no longer matches, with `state.planNote` saying why. Don't set `state.exact = null` by hand; change the input and let the guard work. `resultLive(R)` says whether a stored result still applies. `PLAN_OF` keeps each draft's plan while the app is open.
- **Solver:** `runSolve()` (button) calls `solveExact()`. The plan that waits is solved first, gap 0.0005. Flags: `limit`, `rough` (small-move checks skipped), `outOfTime` (only the waiting plan was found). `planOk()` rejects results without a real 15, 11 and captain. `weekLimits` lifts the 3-a-week limit only for weeks with more drafted or forced moves. An impossible set of rules sets `err.why`, the rule kind to change. How sure needs `SURE_MIN` = 5 finished re-runs.
- **Five free transfers, one or two-week plans:** the bars are unchanged (dropping them gained nothing in replays), but the unfiltered plan is offered as the alternative and the card says it costs nothing.
- **Chips:** `RULES.chips` is this half's set (week, "auto", "off"); `RULES.chips2` is the next set (weeks only, from GW20). Use `setChip`, `clearChipAt`, `chipsFor(g)`, `chipHalf()` and `solveChips`. `tidyPlans()` runs after the data or team loads: it clears past chip weeks and rules and moves chips2 across after the half.
- **Window:** `planN()` (each draft's `RULES.H`, default 6, Squad slider only) is separate from `aheadN()` (Players and Fixtures).
- **Transfers already made:** `state.squad.made = {gw, moves: [{out, in, price}], was}`; sheet `openMade` / `drawMade` / `saveMade` / `undoMade`. It is replaced when FPL's squad for that gameweek loads.
- **Tests:** `NODE_PATH=$(npm root -g) node tests/planner.test.js [group]`, about 75 seconds; `FULL=1` adds 40 random option sets. Fixtures hold no names or team IDs.
- **Slow phones:** at a 5x slowdown the 15-second limit isn't enough for six weeks (61 and 27 seconds needed). A shorter player list didn't finish either when tried.

### Background solving and the plan card

Planner solving (module after newHighs): `solverFiles()` fetches vendor/highs.js and highs.wasm (or the inlined copies), compiles once and builds a blob worker from `[buildLP, branchBound, planSolve, solveData].map(String)`. Those four functions must stay self-contained: only BENCH_GK, BENCH_SLOTS and each other. `workerJob` = one worker per solve, terminated at the end; `solveJob(d, lim, live)` retries once and falls back to the page (15 s cap). `live()` is polled every 200 ms; false throws CANCELLED. CANCELLED and DOWNLOAD must be rethrown by any catch in solveExact.
- Model: only s, x, f, chips, ft (and z when needed) are whole numbers. `planSolve`/`branchBound` replace HiGHS's search and prove plans to GAP_PTS = 0.05 points. The smaller model with HiGHS's own search was NOT faster. If HiGHS's createModel is missing, solveData falls back to h.solve.
- Evidence: 52 cases against the first model (tests/fixtures/reference-model.js) within 0.022 points, 47 with the same week-one moves. Replay re-run with this solver: 0.0 / -4.3 (squads ±3.2, with gameweeks ±5.8) v the shipped one; +5.0 / +25.0 v the old planner. Speed: 28.4 to 13.7 s and 12.9 to 7.1 s on a busy machine; freeze 8.9 to 0.12 s; 0.24 s with the page slowed 4 times.
- UI: `askRow`, `solveBtns`, `drawSolving`, `stopSolve`, `planReady`, `findAlts`, `seeded`, `moveWord` (one set of labels), `shortStay`, `capLine`, `HONEST`. moveDecision takes n (moves that week) and uses that week's free transfers for later weeks. How sure: seeded noise, silent until all 8 are done, solid at 7+.
- viewMine no longer runs transferIdeas outside the old plan mode (it was slowing every Squad redraw).
- Tests: `node tests/planner.test.js`, about 80 s; FULL=1 adds the 52-case comparison (about 7 min).
Corrections to the v6.62 figures: +29.2 ±7.2 counts squads only, about ±16 with gameweeks resampled; +4.9 ±2.9 is about ±4 to 5; the 2-point bar +18.6 ±4.8 is about ±9; the 1-point bar with bench weights on is +9.0 ±13 last season and -2.7 this season. About 24 variants were tried on the same two seasons, so the winner's margin is probably flattering. Moves delivered 0.46 of the projected gain (first week 0.85, later weeks 0.33; last season 10.9 projected and 6.1 actual, this season 10.7 and 1.5).

### Loading and state

- Boot: `loadData()` shows the last good copy (`lastGood()`, Cache API) if that gameweek’s deadline hasn’t passed, then `fetchData()` (cache "no-cache" plus ETag, 30 s limit until the server answers). `setData(data)` does everything that comes from the data file, clears the caches worked out from it (TEAM_FORM, XG_BINS, CS_BINS, ROLE_NORM, VAR_RATIO, TEAM_SHOTS) and the plans, and runs on every swap. `start()` adds the one-time set-up. Any new cache worked out from D must be cleared in setData.
- Newer numbers: `NEW_DATA`, `offerData()` (swap if not `busy()`, no plan on screen and near the top, else the #newnums button), `swapData()`. `checkData()` for later checks.
- Background redraws must call `softRender()`, not `render()`: it waits while someone is typing, has a sheet open, is dragging or solving; `flushRedraw()` runs on sheet close and focus out.
- `tick()` each minute and `wake()` on return: live.json after 5 min, data.json after 30.
- Deadline: `gwLocked()`, `firstOpen()` (0, or 1 once the first gameweek is locked), `nextNumbers()`, `lockedCard()`. planStart() is never before firstOpen(). `nextNumbers()` assumes daily runs at 08:00 and 18:00 UTC: change it if the schedule changes. When state.squad.syncedGw >= the locked gameweek, the free-transfer count is already next week’s, so draftState doesn’t add one.
- Chips: `chipPlanSteps()` is a generator; `chipPlan()` runs it in one go, `chipPlanSoon()` in pieces for Home (#chipslot).
- Saved settings: `STORE_SHAPES` near the top checks each store once, before anything reads it; importSettings uses the same list and skips fpllab.proxy.v1. Add new object or list stores there. `resetStores()` keeps the FPL ID, league, guide, version, home-screen and relay entries.
- Drawing errors: render() catches them and shows `drawError()`.
- Import: `fplBatchTwice()`, `badReply()` (404 isn’t a failure). importMine is all or nothing; `syncMyTeam(force)` always replaces the squad when the person loads a team. `retryLeague()`, LEAGUE_FAIL.
- Sheets: `sheetHistory()` pushes one history entry ({sheet: 1}); popstate closes the sheet; `sheetClosed()` removes the entry.
- Solver files: loadHighs throws Error("DOWNLOAD"); `solveErrorHtml()` shows it.
- seasonAuditJs and decisionsVsLuckJs leave out Free Hit weeks and ignore Free Hit sales. The engine’s Python season_audit was not changed.
- Measured (4x slower processor, 1.6 Mbps, 150 ms): first visit 5.5s to 4.2s, returning 4.1s to 0.87s.

### Players, player pages, Home

- Helpers: `anNum(n)` (a/an before a figure), `plural(n, one, many)`, `norm` / `nameMatch(p, nq)` / `clubMatch(t, nq)` for EVERY name search (43 special-letter names tested), `dcReal(p)` = DEFCON chance allowing for minutes (use it, not the raw figure), `cantPlay(p)` = flagged and 0% this week.
- Player page: `newsBox(p)` is first on Overview; `summaryText(p)` filters the engine's summary by matching sentence openings (“Big gap with FPL”, “FPL’s figure”, “He usually starts”, “His minutes are the big risk”, “bench or rotate”, “This week”, “He’s the”). If the engine wording changes, update it. `disagreeLine` is the only FPL-gap paragraph.
- `statusChips` uses `season.xg_total` with penalties removed through the penalty flag in `p.shots` (there is no `season.xg`).
- Players page: `plSort()` (sort in force, including quick views), `plKeep(pl)` (filters, quick view, 270-minute floor for npxg/xa/box unless searching), `plList()`. `QUICK[k][1]` may be a function. The slider shows 1 when sorting by next gameweek; `state.pl.watchAhead` handles the watchlist. `.plsticky` holds only positions and the summary; the floating button is gone; `.slimwk` is the compact slider.
- Transfer out: gains come from `teamDiff` on the draft's squad each week over `planN()`; `state.tqSort` = points | value.
- `buildVerdicts`: a backup keeper is Hold while the other owned keeper is fit, starting and projected higher. The 4.5-point Sell line still compares two players; test before changing it.
- Home: `planNow()` returns the draft's plan for this gameweek only when `resultLive()` and it starts from the first week; `homeMove()` words the single best move. “Do it now” remains only on drafted moves.
- `removeFromSquad` offers Undo (`undoRemove`, `data-undoremove`).
- Evidence: scan of 540 players: impossible ranks 216 to 0, “a 18%” 45 to 0, −0.0 36 to 0, median Overview 411 to 373 words. Pinned block 351 to 106px on iPhone 13.

### Fixtures, Teams, Chips, Season, Accuracy

- Swings: `swingNote(vals, a, up, N, gap)` writes the turning-week line (72 labels checked, 0 false).
- One-week Fixtures: `.tick.wk1`, `oneRunCell`.
- List rules: `goodGet(p)` (fit, and not Sell or Don't buy) for every get list; `strongKeep(p)` (Buy, or Hold 85+) never appears under move on.
- Team text: `artFor`, `aPct`; talisman rank is among all regular players (`talismanRank`). MANAGER_CHANGES badges end after `MGR_GAMES` = 6 league games.
- Chips: `chipOrder(c)` tries every way of giving held chips one week each and keeps the best. Returns pick, gain, left, tie, leftAlt, near, wcGain. TC is compared as extra points + 6 x haul chance; totals shown are points. The Wildcard joins only when the set is about to expire (3 weeks or fewer, or no more weeks than chips) or it gains 12+; it is counted to the last main week and later chips use its squad (`wcAt` from `chipPlanSteps`). `chipMoved`, `chipCallOwn`, `chipNextHtml` (next set preview, 8 weeks). The three-chip example gives 19.97, matching the reviewer.
- Set pieces: `spFit`, `spFirst` (first taker who can play); chip class is `.spmain` (`.top` clashed with the page header).
- Tips show only on a page's main view (`TEAM_VIEWS` in `placeTip`).
- Dark pills use CSS variables --inf/--inft, --wrn/--wrnt, --hotb/--hott, --coldb/--coldt.
- Accuracy page: `accuracyHero` pools both re-runs. It reads per-week mae_avg, rmse*, rank*, cap_pts, cap_fpl_pts and cap_avg_pts from D.accuracy.weeks and D.accuracy_prev.weeks when present, otherwise corr and the summaries. `calByPos()` uses season_hist. `oddsShare()` and `oddsFit()` read meta.odds.
- `laterCut(n)` / `laterNote(n)`: later-weeks sentence from meta.later (list of six shares, coming week first, or {shares: [...]}); shown only when present and 2%+.
- Correct the old notes: the bookmaker weight is about 50% this season (not 90%), fitted on 130 matches of this season.

### Second review (24 Dec 2026)

- A Wildcard you've told the app you've played (`state.squad.made.wc`, `wcPlayed()`, the switch in `drawMade`) is marked used, and `chipAt`,
  `chipsFor` and `solveChips` read this week's Wildcard from it for every draft: free moves, no other chip, no extra free transfer. Never copy it into a
  draft's `chips`. `chipOpen()` is the first week another chip can be played (after a played Wildcard, or a deadline that has passed).
- `chipPlanSteps` leaves out a gameweek whose deadline has passed (`fo`), so nothing downstream can offer it; past the set's last week it looks at the next set. `c.wc.n` = weeks the Wildcard is judged on.
- `resultLive` also needs `result.at` to match the data run, so Home drops a plan as soon as newer numbers arrive, as the Squad page does.
- The plan that waits never plays a Wildcard or Free Hit this week unless it's set for this week (`laterOnly`).
- `applyPlanToDraft` prunes before taking the signature; `draftSnap` keeps the plan's signature so Undo gives the plan back.
- `STEPPING` / `WANT`: a tab tapped while a closing sheet steps back is opened afterwards.
- `site/history/backtest_2025-2026.json` was made again with the final engine (MAE 1.954 v 2.222, top 10 picks 5.04, captain 7.34 v 5.17). When the
  engine changes after a backtest was saved, make it again: only a new MODEL_VERSION does that by itself.
- The planner tests set the page's clock to before GW17's deadline (`setClock`), so they don't depend on today's date.

### Still open

- Not tested: a real iPhone or Android phone, Safari, a live match, a real deadline, the timer and the new workflows on
  GitHub and Cloudflare, bookmaker parsing on live replies.
- Left out on purpose: a Sell verdict based on whole-team gain (the
  4.5-point line needs its own test).
- Next idea, waiting for Charles's answer: add the 2024/25 season (in FPL Core Insights; no shots file) and test whether
  it improves predictions.

## Changes in v6.65 (match cards)

- Matches (`viewMatches`, `matchCard(f, withDay)`): the design Charles picked from mock-ups. Goals expected and clean-sheet chance for both teams in
  the Fixtures colours (`xgClass`, `csClass`), one win bar, your players' points under their own team, controls on one line. All of it uses the blended
  `f.lh` / `f.la`, the figures the projections use. Classes `.mxc`, `.mxn`, `.mxw`, `.mxy`, `.mxtools`.
- Bookmakers show on the card only when a team's win chance differs from our own model by 8 points or more (`matchOdds`). Both win bars moved to the match
  page (`matchBars` in `openMatch`), with the One-sided / Open game / Tight game tag; the whole card opens it. Service worker cache fpl-lab-v19.

## Changes in v6.66 (Transfer out)

- `openTransferOut`: opens on everyone you can afford, most projected points in the pitch's gameweek first (`c.ep[i]`), as Charles asked (like Solio).
  Two switches: Can buy / Any price (`state.tqWho`, back to "can" each time a player is picked) and GW17 / 6 GWs / To team / Value (`state.tqSort` =
  week | window | points | value). Any price also lists players he can't buy, greyed and not tappable, with the reason (`whyNot`: £ short, three from
  the club, banned, draft limits). A line names the top scorer at any price when he can't be bought. 30 at a time (`state.tqN`, Show more).
- What he adds to the team stays on every row, because the most points that week isn't always the best move. Classes `.tqbar .tqtop .tqoff .tqno`.
  Test group "transfer out". Service worker cache fpl-lab-v20.

## Changes in v6.67 (Transfer out, after an independent check of v6.66)

- `openTransferOut` now replays a trial copy of the draft for every player (`withMove` + `replayDraft`), so the money, the −4, "to your team" and
  who can be bought are exactly what tapping him gives. Don't work any of these out separately again.
- `withMove(ms, g, outId, inId)` is the one place that adds or edits a drafted move (`addDraftMove` uses it). Replacing someone bought this week, or
  bringing back someone sold this week, edits the move already there: A→X and B→Y, then X→B, becomes A→Y. No extra transfer, no lost move.
- Notes above the list: the −4 (only when it's real), a later week's −4 this causes, and later drafted moves it takes off. A Free Hit week shows a
  message instead of a list. `replayDraft` weeks carry `owned` (players held since the start, for selling prices).
- Search redraws only `#tqres` (mode "typing"), so the box keeps its cursor; switches keep the focus themselves. On wide screens the sheet follows the
  pitch (`followTransferOut`, mode "follow"), and rows carry `data-draftgw`, so a move always lands in the gameweek shown on the sheet.
- Any price also lists players you already own ("in your squad"). Value shows the pick score as the big number. Greyed rows keep readable text.
- Test group "transfer out with a draft": 120 random moves checked against the replayed draft. Service worker cache fpl-lab-v21.

## Changes in v6.68 (the planner page)

Charles asked for plan styles that really differ, a redesigned transfer page (Solio's layout, public pages only), and his
points against the average team. Squad > Team is now the planner. Mock-ups came first; he picked the layout.

- **Three plans** (`PROFILES`, `withRisk`, `profSet`, `profRes`): Safe / Balanced / Aggressive cards, under More > Safer or bolder
  since v6.78. Solving works out the chosen one; the other two are solved only when that fold is opened (`solveOthers`). Safe and Aggressive use
  adjusted points ep ± w × variance × (1 − 2 × EO), captain ± w × variance × (3 − 2 × EO), w = `SWING_W` = 0.03; Balanced is
  plain points. Replays: they change the spread, not the average, so Balanced stays the default; 0.06 lost 150 points last season
  for Aggressive. This replaced `riskEp`'s blank and haul bonuses, which barely changed any plan.
- `worth(steps)` = points − hits + RULES.ftv per free transfer left. Use it, not raw totals, to compare two plans that hold
  different numbers of transfers (the edge, What if). `edgeOf(res)` is the figure the decision card shows.
- `pickProfile(k)`: a plan that isn't ready never clears the one on show; `state.wantProf` opens it when it is. PROF_ID++ cancels
  the background plans (switchPlan, setData, guardPlan).
- **One gameweek model** (`weekModel(i)`): what's on show in week i (draft, plan, what-if case, or a plan carried past its end),
  used by the pitch (`pitchView`), week boxes (`weekStrip`), side panel (`sidePanel`), curve and Season table. `m.out` is the
  player ruled out in a what-if: always read points through `EPM(p, m)`, never EPW, or he counts again.
- **Line-ups belong to a draft**: `luOf()[gw]` = {xi, cap, vice} by gameweek NUMBER, saved with the draft. `state.lu` is gone.
  `planOnPitch` also compares XI and captain, so a captain-only plan can be used.
- **Best-week chips**: `RULES.planChips` marks a chip week the plan chose. `planSig` and `solveChips` read those as "auto"
  (`chipAsk`), `setChip` by the user clears the mark, `dropPlanChips` puts them back to "auto".
- **What if** (`runWhatIf`, `whatIf`): this week's moves stay, one player is ruled out from next week, the rest is solved again.
- **Average team** (`avgScore`, `fieldEO`; engine `average_team`, `average_record`, `meta.average`, `avg` in each gwN.json):
  ownership and projections, +3.5 for chips and late changes (`AVG_ADD`). About 6.9 points out on a typical week over 48
  gameweeks. The page and engine must give the same number; change both together.
- **Points curve** (`curveBlock`, `pointsCurve`, `gapReasons`), Season table (`seasonTable`), looks of the pitch (`LOOK`, `LOOKS`,
  `setLook`, `fpllab.look.v1`), Players > Prices > Bought and sold (`boughtSold`, from price_info's `tin` / `tout`).
- Traps found in the two reviews: a new `data-…` button on the planner must also be added to its listener's `closest(...)` list; test by
  tapping the real control, not by calling the function. `softRender()` waits while any select or slider has focus, so a direct tap
  should redraw with `softScroll(render)`. `chipAsk(k, R, s)` and `dropPlanChips(R, s)` need the start week, or a chip used in GW17 is
  offered again when planning from GW18. Anything that changes `p.ep` must clear FIELD_EO.
- `body.wideplan` widens the page for the planner only. Badges on the pitch: `.pbadge`; big-number tiles: `.ptile`.
- Replay figures corrected: `proj6.py` had divided prices by ten twice. With real prices the 1-point and 2-point bars show no
  measurable gain, if anything a few points lost (they stay because they stop pointless transfers; retest after GW17). The v6.62 and v6.64 figures above were all affected. See
  research/planner/README.md. Scripts: `profiles_data.py`, `profiles.js`, `profiles_sum.py`.
- Tests: groups “three plans”, “plans and drafts keep apart”, “controls on the planner work when tapped”, “the average team and the week boxes”, “what if and the season
  table”, “looks of the pitch”; AverageTeam in test_engine.py. Service worker cache fpl-lab-v22.

## Changes in v6.69 (fixture colours)

- Dark mode's `--f1` to `--f5` were too dark to tell apart (dull green, near-black, brown). They are now bright green, light green, light grey, orange
  and red, checked for colour blindness (neighbours at least 8.9 apart). `.pitch, .fxkey` set the same five in light and dark, so the pitch never changes.
- `fxKey()`: the Great / Good / Average / Hard / Very hard key above the pitch, for the Fixture and Next 5 views only. The note under the pitch says why one
  match can be good for an attacker and hard for a defender. Text on a fixture colour must use its `--t` partner, never plain white.
- Service worker cache fpl-lab-v23.

## Changes in v6.70 (minutes check, polite downloads, flags and line-ups)

- **football-data.co.uk, at most twice in any 7 days.** The site allows light automated downloads, twice a week at most, for private use. Until now every
  run downloaded from it. `engine/football_data.py` is the only code that may download from it, and only on GitHub Actions on main. Never add another
  download, including in backtests. An occasion is claimed by pushing a line to `research/football-data/log.json` BEFORE the download (`claim`, `push_file`);
  any doubt means no download. Never delete or reset the log, and never let code create one. `MAX_CLAIMS` = 2; `not_before` in the log is 1 Jan 2027, because
  the old runs used up the allowance (move it to seven days after the release if that is later than 25 Dec). `derived.json` holds worked-out figures only,
  never prices or raw files: the repository is public. The engine reads only that file (`fd_store`, `load_results_file`, `fd_coming`, `upcoming_referees`,
  `saved_referees`; `FD_ODDS_DAYS` = 4, `FD_REFS_DAYS` = 8). The plan is to stop using the site once our own odds record is long enough.
- `fit_book_weight` keeps 50% while this season has fewer than 20 matches of saved odds (last season alone would give 95%).
- **Our own odds record**: `save_odds_record` writes `site/history/odds_gwN.json` until each deadline (implied goals and chances, number of bookmakers, our
  model's goals; no prices). Use it later to set the bookmaker weight.
- **SportsGameOdds removed** (its free plan has no Premier League, and it never ran). `p.bk` and `meta.sgo` no longer exist.
- **`engine/flag_watch.py`** (research only, never fails a run): `research/flags/gwN.json` (FPL's flags and our start chance) and `research/lineups/gwN.json`
  (Touchline Wire's elevens, one request a run, last 36 hours only); `research/lineups/report.md` scores both against who started. Their field names weren't
  confirmed when written: read the "Line-ups:" lines in the first log inside 36 hours of a deadline and fix `parse_lineups` if it finds none. The credit on
  the About page must stay while we use it. Review after four to six gameweeks, and test before letting any of it move a projection.
- **What FPL's figure is**: this season ep_next = form (points a match over 30 days) x chance of playing, with no opponent. Beating it means beating recent
  form (`FPL_IS` in index.html). Keep the simple season average beside it and don't claim more.
- **Minutes check** (`minCheckRows`, `mckDoubt`, `openMinCheck`, `mckTap`): up to 8 players whose minutes are uncertain and matter, the user's squad first; one
  tap for Starts, 50–50, Bench, Out or Leave. Home card within 48 hours of the deadline, link on Squad > Team. A correction is an ordinary MINS entry plus `mc`
  (gameweek), `a` (answer) and `n` (his news then); `clearOldChecks()` removes it when the gameweek changes. Entries without `mc` are the user's own: never touch
  them. Call `minsChanged(id)` after any change to MINS. It reads “Minutes risk: X is back from injury” from the engine's summary, so change the regex if that
  wording changes. List cut-offs and minutes per answer are judgement or simple averages, not fitted; whether corrections improve forecasts hasn't been measured.
- Fault fixed: custom minutes didn't move the Lab captain score (`p.cap`), so a player cut to 45 minutes could still be the captain pick.
- **How we compare** (24 Dec 2026, replaces an earlier, kinder estimate): FPL Bench (fplbench.com/methodology) picks each site's best £100m squad before every gameweek (vice x1.0322,
  bench keeper x0.0194, subs x0.2603 / 0.0751 / 0.0165) and measures error over players owned by 1%+. A copy of its method gives its own figures for FPL to within about 0.03 RMSE a week (points
  can differ more: one swapped player moves a week). Corrected 25 Dec (deadline odds, latest news, their player pool), GW2-16: RMSE 2.974 (12.6% below FPL's 3.4025) against FPL Review 2.916 (14.3%) and Solio 2.929 (13.9%); 11th of the 19 sites
  with every week. Gaps 0.057 (se 0.014, behind in 14 of 15 weeks) and 0.045 (se 0.015, 12 of 15), so they are real; 0.073 in GW2-9, 0.039 in GW10-16, and GW2 alone is about a quarter. Squad points 962 against Solio 1048 and
  FPL Review 1002, mostly noise. Average miss, top-15 picks and ranking are about level. Main suspect: who will play (70 players others picked and we doubted: we said 37%, 61% did it). That is inference, not proof. Rescaling or blending in FPL's figure doesn't close it. Don't republish their table or tune to it.
- Tests: `tests/test_engine.py` has 74; planner group “minutes check”. Service worker cache fpl-lab-v24.

## Changes in v6.71 (model 2026.12-d)

- **DEFCON from action counts** (`USE_DEFCON_COUNTS`, `DEFCON_FIT`, `DEFCON_FIT_NOT_LAST`, `defcon_rate`, `defcon_actions`, `defcon_chance`, `DEFCON_TEST`): actions per 90, weighted to recent games,
  scaled for the opponent and pulled towards last season's rate and his position's, then a negative binomial for the chance of 10 (or 12). Near misses now count. Three seasons (2024/25 added), settings
  from the other seasons: DEFCON points' squared error better in all three (-0.0046, se 0.0009; 60 of 83 weeks), weeks 2 to 6 too; total points too small to see. `dc_hit` is still the hit rate shown.
  Refit both sets at the end of the season.
- **Forwards' extra assists: built, tested, OFF** (`ASSIST_FACTOR_IN_POINTS` = set()). Forwards run 0.24 a game too low (projected 2+): about half is assists, then bonus and minutes; not finishing, not Haaland.
  The fix helped the coming week for forwards projected 2 to 4 only, weeks 2 to 6 got worse, and picked teams gained nothing. Next question: what makes forwards projected 4+ too high.
- **Rejected on three seasons**: a bookmaker weight above 50% (worse in 2024/25 and 2026/27); team ratings from past odds (only passes with settings chosen after seeing all three seasons; retest once
  `derived.json` has season rows); every setting in the sweep (team decay and prior, share prior, style, recency). None of this gets the error to 14%; don't tune towards that number.
- **Minutes checked by hand, for everyone** (`engine/minutes_check.py`, `.github/workflows/minutes.yml`, `research/minutes/`): the owner turns on Owner tools (#owner, or five taps on the version), answers
  Minutes check and taps "Send"; GitHub opens with a filled-in issue. Two checks that the writer has write access, strict parsing, commit to main, update.yml, a reply, and the issue closes. Never put issue
  text into a `run:` line. `hand_checks()` and `project(..., hand=)` apply answers to the coming gameweek only, never in backtests. An answer lapses when FPL's news changes and at the deadline; FPL's "out"
  always wins. `minutes_for()` must match `mckMins`, and `mark()` must match `mckMark()`. In the app use `weekMins(p)`, `play60(p)` and `rotCut(p)`, not `p.mins` / `p.p60`. gwN.json keeps the model's own
  figures beside the published ones; `research/minutes/report.md` compares them (about 100 answers before it means much). Fault fixed on the way: FPL's news dates were lost in every live run.
- **Planner record** (`research/planner/live/`, `planner-record.yml`): 24 made-up squads, each with five teams (Balanced, Safe, Aggressive, best single move, never transfers), solved by the site's own page code before
  each deadline and scored afterwards. Never edit panel.json, gwN.json or actual_gwN.json. record.js names app functions (see its HOOK): renaming one breaks it, and tests/planner-record.test.js catches that.
  Read nothing into report.md before 6 to 8 gameweeks.
- **Phone notifications, OFF** (`push/`, `site/news.json`, app module `NTF`): nothing shows or is sent until the repository variable FPL_PUSH_URL is set (steps in push/README.md). Never rename the `Hub` class or delete its
  migration: that deletes every sign-up. A 404 for news.json means switched off. Ask for permission straight from the tap. Links use `?n=1#page`. Add a What's new line on the day it's switched on.
- None of this has run on GitHub, Cloudflare or a real phone yet: the first hand-check issue, the planner record's first run and the first real notification need watching.
- Service worker cache fpl-lab-v25. New suites: test_minutes.py, push.test.mjs, push.app.test.js, planner-record.test.js.

## Changes in v6.72 (seven screen changes, minutes answers count halfway)

- **Players**: five full rows on the first screen (was two). On phones the weeks slider is behind the "Next gameweek" button and search behind the magnifier.
- **Starts wording** replaces High / Medium / Low confidence: Likely to start, Usually starts, Few recent starts, Not certain to start, Start in doubt, 50-50 to start, Not expected to play, Can't play this week.
- **Home** says captain, transfer and alerts once, in "Your three decisions". **Captain** opens with the best three reasons, then "More reasons (n)". **Squad** has one button: Show my plans, then Stop, then "Solve again"
  in the folded row (this replaces the older notes on the solve bar and "Solve from GW18").
- **Colours**: light mode uses the pitch's five fixture colours everywhere; `--g1` to `--g5` are the darker set for thin signal bars. No text under 11.5px on Players, Fixtures and Teams; sheets may still have some.
- **Minutes answers count halfway** (`minutes_check.halfway`, `hand_blend`, `mckHalf`, `mckOwn`): Starts, 50-50 and Bench meet our own chance in the middle; Out counts in full; "Starts" never lowers a player
  and "Bench" never adds minutes. Made-up answers for the 8 least certain players a
  week, three seasons, change in squared error: answers right 70% of the time +0.158 replacing v +0.002 halfway; 80% +0.078 v -0.034; 90% -0.015 v -0.077; 97% -0.080 v -0.106. `mckFull` = `minutes_for` = what an answer stands for by
  itself (sent in the message and used to rank the list). `build()` runs the coming gameweek without answers first, then mixes. Keep the app and engine rules the same; both suites check it.
- Service worker cache fpl-lab-v26.

## Changes in v6.73 (Fixtures page)

- `viewSplit`: each club is its shirt (`shirt`) and full name (its real badge since v6.79, the owner’s decision: see there). Under the name: the total for the weeks shown, or "Easier GW20+" / "Harder GW20+" (`turnOf`, counts only weeks with a match).
  Gone: the Run column, the Best / Getting better / Avoid pills, the count of your players per club (`i.mine`) and the unlabelled legend.
- `fxScale(mode)`: Great to Very hard with the figures each colour covers, also in the colour key sheet. The Squad pitch keeps the words-only `fxKey()`, because it mixes goals and clean sheets.
- `xgClass` and `csClass` grade the rounded figure people see (`to1`, `to2`), so the same number has the same colour everywhere. Before, one 1.6 could be grey and another green.
- `diff()` (player pages, head to head) now uses the same two graders; its own cut points are gone. A turn note only shows when the weekly totals agree with it, and Both ranks clubs by `worthOf` (5 for a great match down to 1), so a double counts twice.
- The weeks slider sits behind a "5 weeks" button under 700px (`state.fxWk`, `[data-fxwk]`). Test group "the Fixtures page". Service worker cache fpl-lab-v27.

## Changes in v6.74 (player pages, one tag a player, DEFCON history, Teams maps)

- **Match file**: the engine writes `site/matches.json` with data.json (every player's matches and the points from each part). The app downloads it only when needed: `loadMatches()`, then `playerMatches(id)`
  (null = not loaded, [] = hasn't played). It isn't in git. live.yml must keep copying it from the live site, as it does mcp.json, or every live run removes it. A double is ONE row (`n: 2`) and its parts
  may not add up: never count actions, use `b.defcon`. setData() clears `MATCHES`.
- **Player page** (`openPlayer`, `PTABS`, `ptabNow`): Overview, Matches, Fixtures, Stats; an old saved "role" tab opens Stats. `state.pz` = {open, all, far}. Redraw with `redrawPlayer(id, selector)`. `needMatches` / `matchesWait`
  handle loading, failure and Try again. Classes `.pz-`. `forAgainst(p)` gives up to five [title, detail] pairs a side: every flag, and one yellow from a ban, must be under Against.
- **Rows**: build every player list from `rowName(p)` and `rowSub(p)` (or `playerRow`). The next match is a coloured box (`gradeChips`): goals for MID and FWD, clean sheet for DEF and GK. The dot (`mineDot`) only means "in your squad".
- **Tags**: one at most, the first that applies in `playerTag`: can't play, may not start, 1 yellow from a ban, Due points, On penalties. Red, amber, green, grey (`.ptag`; `.rtag` is the form table's). `rowTag` lets a quick view
  show its own figure unless there's a risk. "Rarely starts" = one start or none in the last five and under 50% for an hour (judgement, not fitted).
- **Same words everywhere**: `startKey` and `START_WORDS` are the only source for words about starting; `startTag` turns them into the tag, and `forAgainst` uses the tag's own words. A new tag needs a matching line in `forAgainst`.
- **Gone**: signal bars, minutes dots, player types, Boom or bust / Ceiling / Safe floor tags (the Captain page's lenses stay), the Role tab, the radar on the player page (Compare keeps it), what-if chips, and setting minutes by hand.
  Saved forecasts keep the shape ["", haul, blank, due]; the accuracy page checks Due points only.
- **Minutes check is for the owner only** (Owner tools on). `clearOldChecks()` deletes any other saved minutes at start-up, and turning Owner tools off clears the answers. This replaces the v6.70 note about the user's own
  minutes. Keep `fpllab.mins.v1` in STORE_SHAPES so old exports still import.
- **DEFCON page** (`defconView`, `dcRecord`, `dcBoxes`): Past gameweeks or Next match. Its slider is `state.dcN` (default 6) and must not change the look-ahead: a shared weeks slider only does that when it has `data-ctx`.
- **Teams maps** (`zoneMap`, `spreadOut`): one function draws the shirts and the list below from the same `o.at(t)`; never work a zone out twice. Quality map: 55+ is good (`GOOD_END`, as on the tiles). Form map: attack 50+ is
  strong, so a club at 53 is strong on one and not the other; each help sheet says its own cut-off.
- **Expected table** (`deservedRows`, `DUE_GAP` = 3): compares the rounded points on screen and ranks by total points; `leaguePositions()` ranks by points a game, so the two can differ when clubs have games in hand.
- `sheetSwipe`: pulling down closes a sheet only from its top; sideways changes tab from anywhere on it. Thin bars use `--g1` to `--g5`, not the fill colours.
- Test groups "player rows and tags", "DEFCON over past gameweeks", "the player page", "expected table and team maps". README screenshots are still the old ones. Not tried on a real phone. Service worker cache fpl-lab-v28.

## Changes in v6.75 (live)

Live scores every 30 seconds, live league tables and a live overall rank. The relay reads FPL once for everybody, a data run publishes one anonymous sample, and each device does the rest.

Server side:

- **Relay** (`worker/src/live.js`, GET `/live.json`): one Durable Object, `LiveGame` (binding LIVE, migration v1: never rename or delete it), keeps FPL's last good live reply and shares it. `poll` says when to ask
  again: 30 seconds during matches, 5 minutes between them, 10 when all are over, an hour once final. FPL failing: the last good copy with its own time, and waits of 30 seconds, 1, 2 and 5 minutes. `refuse()` drops replies
  for another gameweek or with players missing. It isn't counted by the visitor limit. Each phone's check is one Worker request. The free plan allows 100,000 a day for ALL the Workers together, and past it
  the site goes down too, so there's a brake: the relay counts its requests (`counted`, `count`) and `BUSY` stretches `poll` to 60, 120 and 300 seconds from 30,000, 50,000 and 70,000 a day. It doesn't see the other Workers' requests.
  With a saved copy nobody waits more than 2.5 seconds for FPL (`WAIT`), and a match still "on" four hours after kick-off no longer keeps the pace at 30 seconds.
- **Bonus** is worked out per match (`matchBonus`; the same rules in `bonus_to_add`, `engine/live.py`): from 20 minutes. FPL's own wins once it appears in the breakdown, a player's bonus or the match's list; each player then gets
  only what his points don't have yet (his `stats.bonus`), so none is lost or counted twice. `pts` includes it and `b` is all of it, ours or FPL's.
- **Sample** (`engine/rank_sample.py` writes `site/ranksample.json`, not in git): about 200 overall league pages for the total at every rank before the gameweek, then about 1,900 teams, at 5 requests a second. No IDs or names, in the file or
  the log. update.yml makes it after a deadline; live.yml keeps the site's copy, or makes it if missing. Any problem means no file and a warning. Curve rows are [total, managers with more points, plus 1].
  `DEEP` = 0.9: at 0.97 two runs in five would have made no sample, because the last page read is a random one from the bottom 5%.
- **Fallback**: `site/live.json` from `engine/live.py`, with the same players and clubs but no matches.

App side, all in the module "v6.75: live" in `site/index.html` (classes `.lw-`):

- **Feed**: `loadLive()` asks `<relay>/live.json` every `poll` seconds, only while the page is visible, with longer waits after failures (`liveWait`), and falls back to `site/live.json`.
  `takeLive(j)` keeps the newest, drops older ones and redraws only when something changed (`liveDraw`: keeps scroll, sheet and focus). After changing `state.live` by hand call
  `attachLiveMine()`: it clears everything worked out from the scores (X, left, ms, calc, table).
- **`liveGw()`** is the gameweek being followed: from its deadline until `covered(gw)`, which needs `meta.last_gw` AND nothing of that gameweek in `meta.pending` (last_gw moves on after the first match). Home is
  the live page while it's set (`onLive()`), unless `state.homePlan` is that gameweek. `#live` opens it too.
- **Scoring**: `scoreTeam({p, c, v, x, h}, liveBoard(L))` is the only set of rules (you, leagues, sample). A sub whose match is still to come waits for the place and scores 0. `teamOf()` undoes FPL's own auto-subs. Your
  total before the gameweek is `my.prev`, never FPL's current total.
- **Rank**: `rankModel(ranksample.json)` gives the same ranks as the Python version it was tested with; a refresh takes under 100 ms on a phone slowed 4 times. `RK` and `rankWidth` are the tested settings.
  Show `calc.show`, not `calc.live`: before the first kick-off (`begun(L)`) and while you're level with your old rank (`place`, `calc.hold`) it's the old rank, because counting half a tie looked like a drop.
  Ranks are shown to three figures with "about". Error by rank is in `openLiveHelp()`: refresh those figures if the sample changes.
- **What's left** (`liveLeft`, `leftPts`): projections from `history/gwN.json`, times the share of the match left. `winChances`: 2,000 shared runs, leagues of up to 50. The chance a benched player comes on (a quarter) is a judgement.
- **Leagues** (`loadLiveLeague`): everyone up to 500 teams, else the top 50 and your neighbours, with the place BEFORE the gameweek (a live place needs every team); 1.5 seconds between requests; kept in the Cache API (`fpllab-live`) for the gameweek. H2H: the relay doesn't
  pass on who plays who, so it shows FPL's table with live points beside it.
- **Afterwards**: `liveShown()` keeps the final scores and rank on `#live` until the next deadline. Without the relay, `liveMs` takes finished matches from the teams' results and minutes from the clock (`onClock`).
- **Rank line**: worked out again from the sample at the end of each kick-off slot; between them, points seen on this device (`fpllab.live.v1`). With a double gameweek only the points seen are used.
- A 404 for a team right after a deadline means FPL hasn't opened it yet (`readTeam`): only someone with no history has no team. Leagues wait until your own team for the gameweek is in.
- **Checked end to end** (25 Dec): the real relay, engine sample and app against a pretend FPL playing GW16 from deadline to final. Points matched FPL's for all 1,830 sampled teams, league places matched a separate calculation, and
  ranks matched the Python method to 0.1%. Against the whole pretend game the rank was about 3% out below rank 30,000 and 6% inside it. Not tested: FPL's real live pages, a real match, a real phone, Cloudflare itself.
- Tests: `node tests/live.test.mjs` (relay) and RankSample in test_engine.py; in the planner suite, groups "live ..." with `tests/fixtures/live-gw17.json.gz` (made-up teams, scores and table; the answers come from the Python version). Service worker cache fpl-lab-v29.
- **First real matches** (GW17, 26 Dec): points matched FPL's for every team compared (80 at a time, during and after five matches); live rank typically 1-4% from FPL's. FPL's own
  points, totals and ranks (entry pages, league tables) move about once a minute, bonus from 20 minutes, no auto-subs. An entry's history page doesn't move. A point or two apart for some seconds is only timing.

## Changes in v6.76 (model 2026.12-e, 30 Dec 2026)

- **Why**: on FPL Bench's scoring (GW2-16) we trailed FPL Review by 0.057 RMSE and Solio by 0.045. Four lines of tests over three seasons (89 gameweeks), settings always from the other two seasons.
- **Six parts, all kept** (removing any one makes squared error worse in all three seasons): players back from injury (`minutes_return`, `USE_MINUTES_RETURN`: a game missed injured used to look like being dropped); starting price
  in the minutes model (`price_places`, fades after about 8 games); ownership and this week's buying on the chance of an hour (`crowd_minutes`, `CROWD_COEF`); clubs' starting ratings (`TEAM_START`, `season_rating`, worth 8 games);
  calmer goal shares (`CALM_GOALS`: shots and box touches count beside xG) and calmer bonus (`CALM_BONUS`).
- **Result**: squared error on players owned by 1%+ -0.065 (se 0.013), 59 of 89 weeks, all three seasons; weeks 2 to 6 -0.083 (se 0.009), 75 of 86. Best £100m squad +1.7 points a week (se 0.85). This season 2.974 -> 2.960: behind FPL
  Review by 0.043 (was 0.057) and Solio by 0.030 (was 0.045). About a quarter to a third of the gap; we're still behind. GW2-16 squad points 962 -> 1007 (FPL Review 1002, Solio 1048, mostly noise).
- **Rejected**: assists counted at FPL's rate plus harder pulls on shares and a bonus table (`level`): as good for the coming week, clearly worse for weeks 2 to 6 (-0.031 v -0.083) and forwards far too high.
- **Settings with a twin**: `SETTINGS_NOT_LAST` lists every setting fitted on past matches; each needs NAME_NOT_LAST (fitted without last season) for last season's backtest. Refit both together. `MINUTES_COEF` is now a dict by which new inputs
  are on ("none", "return", "price", "both", since v6.77 also "habit"). This replaces MINUTES_COEF_THIS_SEASON.
- Live, the week's buying comes from FPL's transfer counts and `total_players` (`own_changes`); offline runs have neither, so it counts as no change there. `crowd_words` explains a move of 10 points or more.
- Checked: wrecking everything after a deadline doesn't move the coming week's numbers. In re-runs, weeks 2 to 6 use cup minutes from after the deadline (the old model did too; live runs can't), so those weeks look slightly better than they are, for both.
- Not re-run: the planner's season replay. `meta.start_games` feeds the "where team ratings come from" bar. Service worker cache fpl-lab-v30.
- **GW17 finished**: our points matched FPL's final ones for all 402 teams compared, auto-subs included; the final live rank was typically 1-4% out.

## Changes in v6.77 (model 2026.12-f, 30 Dec 2026)

- **Why**: 2026.12-e, live for part of 30 Dec, put players of £12m+ too low (Haaland's GW19 fell from 6.0 to 5.5) and gave Furo 18 minutes though he hadn't played all season.
- **Four parts** (prompted by a comparison with Solio, which was never fitted to). (1) `OWN_RECORD_PRICE` = (10.0, 12.0): from a starting price of 10m the calmer goal share and bonus fade
  out, and from 12m a player is judged on his own record (Haaland and B.Fernandes this season). Insurance, not a proven gain: most of the measured improvement is Salah in 2024/25. (2) `USE_MINUTES_HABIT`: players with no minutes yet
  this season; "just back from injury" no longer lifts someone who never had a place (Furo was given 18 minutes). `regular_waiting` is for outfield players only: a keeper still waiting is a reserve. (3) `OWN_MINUTES`: his own average in games of
  60+, not 85.5 for everyone; use `expected_minutes(r)`, never 85.5 and 22.3. (4) `FLAG_CHANCE`: FPL's 75, 50 and 25% doubts count as 66, 37 and 9%. The app shows FPL's own figure: use `fplChance(p)` (exported as `fc`), not `p.av[0]`.
- `CROWD_COEF` was refitted with part 2, so switching that part off alone doesn't give the earlier model back.
- **Evidence** (three seasons, settings from the other two, owned by 1%+): against 2026.12-d squared error -0.079 (se 0.013), 68 of 89 weeks, all three seasons; weeks 2 to 6 -0.097 (se 0.008), 77 of 86. Against 2026.12-e only -0.014 (se 0.007 by
  week, 0.009 by player): likely, not proven. Players of £12m+: 5.94 projected v 6.09 scored (-e 5.45, -d 5.68), but it's 6 player-seasons, Haaland and Salah; without them the premium part adds nothing. This season 2.958 RMSE: behind Solio by 0.029, FPL Review by 0.042.
- **Slightly worse, left alone**: weeks 2 to 6 for keepers and defenders projected 2+ (both already too high there: clean sheets later on, worth its own test); regulars from last season back after months out are too high from GW6 (48 rows).
- **Plan card** (replaced in v6.78): says what waiting would mean ("...than making no transfer this week and buying Gibbs-White in GW20"), what the extra free transfer counts for, that the gains don't add up, and that a 1 or 2-week window only looks that far. The pitch
  badge says "Injured", "Banned" or "Can't play", because "Out" beside "In" read as sold.
- **Funding moves: a real fault, NOT changed.** MIN_MOVE blocks a move adding 0 to 2 points even when it pays for a better one, but lets one that loses points through. Exempting it gave 0.6 to 1.8 more projected points on 3 of 24 squads. Replayed since: no gain (v6.78).
- **Solio's transfer gains aren't ours**: its +29.1 fits the new player's points minus the old one's, even when the old one was on the bench. Ours count what the team gains. Compare plans on one ruler, never the two figures (an inference; its method wasn't seen).
- Service worker cache fpl-lab-v31.

## Changes in v6.78 (the planner page again)

**The page itself was replaced in v6.79** (tiles, folds, “Close call”, “Use this team” and `plannerPage`'s layout). The solver, `ensureSet`, the queue, picking another player and the evidence below still hold.

Charles wasn't keen on the v6.68 page: too sure of itself, too much to read (4,685 px on a phone, now about 2,100), and it changed its mind with the slider. He picked
"a mixture" of four mock-ups. This replaces the page described in v6.62, v6.64, v6.68 and v6.77; the solver, its bars and the drafts are as they were.

- **The page** (`plannerPage`, classes `.pq-`): one status line, a headline, up to three choices as tiles, the pitch with Before / After, the moves, the captain, one button, next week in a line,
  then three folds: What each extra transfer adds, All six weeks, More. Everything older lives in More (`moreFold`, `openMore(key)`): alerts, `solveBar` (weeks and rules), Safer or bolder, What if, Season table,
  Other plans, Compare drafts, chips, captain, the average team, health check.
- **Choices**: `ensureSet(res)` makes the set `{tiles: [{res, base, kind, state}], sel, sure, ladder, jobs}` that every plan on the page shares through `res.set`. Always go through it. `state.exact` is always the
  chosen tile's `res`; `base` is the plan as solved. The second tile (`secondPlan`) is usually one transfer fewer, or different moves, and isn't shown when nothing comes close.
- **Figures on the tiles** are plain points against `baseOf(res)`, the no-transfer plan that buys later. Never use `res.alt` for that. They can rank plans differently from the solver's own measure (`planScore`), which counts
  later weeks less and a saved transfer as 1.5 points.
- **Words**: `choiceWords(facts)` holds every headline and is tested case by case; add a case with any new wording. Within `CLOSE_PTS` (1.0) it says "Close call"; "Make 3 transfers" only when it isn't close and every sale and buy came up in
  `SURE_SAY` (6) of 8 re-runs; otherwise "looks best". Never "Clear call". Home shows the same headline (`rememberResult`). The line under it must agree with the tiles (`bestWords`): it says who leads this week and over the plan, and if ours leads on
  neither, what the solver counts that the tiles don't. Safe and Aggressive say how many points they give up (1+) instead of "Close call". A later start week reads "in GW20", never "this week" (`thisWk`).
- **Rules of a set**: `set.rules` is a copy of the draft's rules taken when the plans were solved. Anything solved for those plans must use `planRules(res)`, not RULES: "Use this team" adds the plan's own moves to the draft, and they would come back as rules.
- **In the draft?** `usedNow()` checks that the draft still holds the plan (`holdsPlan`), not just that the button was tapped. Rows of a move keep their pairs when you change a player (`keepPairs`), and each benched player is named by one signing (`dropsFor`).
- **Home** follows our pick after a solve, or a replacement you pick, then whatever you last used. Tapping a tile is only looking and changes nothing saved.
- **Moves** that pay for each other are grouped (`moveGroups`). Groups show no gain of their own: in about a third of plans they didn't add up to the tile.
- **Other players** (`replaceRows`, `gapWord`, `openReplace`): judged by the whole plan with him in it. "Level" is within `LEVEL_PTS` (0.5). A search must pass `find`, or players outside the best 40 or so aren't there. "Best" can sit on
  someone other than our own pick, because the 2-point rule turned that set of moves down; `topNote` says so.
- **Picking one** (`pickReplacement`) changes this week at once, then `settleLater` solves the later weeks round him. "Use this team" saves him as the user's own move, the rest as the plan's.
- **Solver options** (`solveExact`): `limit0, keepAt0, squadAt0, chip0, exclude, roll, keepBest, noWhy, total`. With none of them the problem sent to the solver is the same as before (52 solves compared). Any option about this week fixes this week's chip too, so a Wildcard can't
  get round a limit. `buildLP`, `branchBound`, `planSolve` and `solveData` must stay self-contained. The planner record's solver fingerprint changes with this release.
- **One queue** for background solves (`queueJob`, `settleDue`): what you asked for, then the second tile, then How sure. A job must stop when `live()` is false and put itself back. Nothing under the ladder is solved until its button is tapped.
- **Weeks**: every saved draft goes back to six weeks once (`own_weeks: 2`), because a short window left behind changed the advice without saying so.
- **Rules replayed, unchanged**: letting a small move through when it pays for a better one gained nothing (-26 +/- 39 points). `NEAR_*`, `CLOSE_PTS`, `LEVEL_PTS` and `SURE_SAY` are judgement, not fitted.
- **Traps**: a new `data-` button needs adding to its listener and to `backTo`, or the keyboard loses its place. Before / After and the tiles must not move the pitch. A plan makes at most three moves a week, so the ladder's fourth and fifth can
  score higher than "the plan".
- **Known limits**: the moves end about 1,750 to 1,800 px down on a phone, not the two screens aimed for (the pitch alone is 634). After "Use this team" a player you picked shows "Yours", and is changed from the draft.
  Not tried on a real phone or in Safari.
- **How good the moves are** (`HONEST`, research/planner/README.md): 712 replayed decisions over three seasons, against leaving the same squad alone for six weeks: +11.0 projected, +8.6 (se 2.2) real, ahead 67% of the time, positive in every
  season. A saved transfer's value isn't counted. This replaces "about half arrived". A bigger set under 0.5 ahead of a single move: 51%, no edge.
- **After the second review** (30 Dec): `betterSwaps(res)` is a last look after `solveExact`: if one other player for a sale improves the whole plan he's used, so the 2-point rule can't leave us on a worse one. A plan with fewer hits goes first when it
  gains more this week and is ahead or within `LEVEL_PTS` over the plan (`secondPlan`'s `first`). A pick is compared on the figures on the tiles (`ownGap`), with the reason when the solver's measure disagrees. `tenthsOf` rounds every
  printed figure. `RULES.result0` keeps this week's answer while a later week is planned; `RULES.at` is the data a draft was last solved with, and Home only blames older numbers when they are older. Home's headline comes from `homeHead(res)`.
- **Two top-level functions must never share a name**: the later one silently replaces the other (the planner's `rankRows` broke the Teams pages). Test group "names and the Teams pages" catches it.
- Tests: groups "names and the Teams pages", "a better player is never passed over", "what Home and the alerts say about a draft", "the headline", "choosing between the plans", "other players for a move", "the replacements sheet", "what each extra transfer adds, and More", "every way off the Squad page", "size of the Squad page", "what the plan's page says and does once it's used", "a plan for a later week, and a Free Hit", "the rows of a move", and seven on the solver options. Service
  worker cache fpl-lab-v32.

## Changes in v6.79 (pictures, a simpler Squad page, best picks, calendar)

Charles chose the pictures and the four pages from mock-ups. The model (2026.12-f) and the solver's maths are unchanged.

### Pictures and data

- **Badges and photos** (`PICTURES`, `badge(t, size, o)`, `photo(p, size, shape, o)`, classes `.pic-b`, `.pic-p`): Charles chose real club badges and player photos on 30 Dec 2026, knowing they're used without
  permission. One line, `PICTURES = {badges: true, photos: true}`, turns either off everywhere: the plain shirt comes back and the About page follows. They load straight from resources.premierleague.com:
  never copy the files into this repository, recolour them, outline them or add shadows. On a fixture colour use `{on: "colour"}`, which puts a white patch behind.
- Always go through the two functions. They choose the lightest file that stays sharp, reserve the space, and fall back to the shirt when a picture is missing or the phone is offline (one pair of listeners,
  `PIC_BAD`, `PIC_SEEN`). A photo is about 90 KB, a badge 15 KB (some of the svg files are 180 KB: don't use them). Heads checked against every frame: 0 of 473 pictures cut. 7 of 360 players had no photo, none of the best 150.
- **Engine**: players and teams carry `code` (their number on the Premier League's site; missing in older saved data).
- **`calendar`** (`calendar_export`): {cups_to, matches: [{ko, c, h, a, gw}]}, every club's league, cup and European matches from 8 days ago. h and a are club numbers, or a name for a club outside the league. Rounds not
  drawn yet aren't listed: a clear diary after `cups_to` means nothing.
- **First odds** (`first` in odds_gwN.json, `add_first_odds`, `book.was` = {at, ph, pd, pa}): only when both came from the same source, or a change of source would look like a move.
- Test group "badges and photos"; Calendar and OddsRecord in test_engine.py.

### Badges and photos on the pages

- **Badges and photos on the pages** (module "v6.79: club badges and player photos", classes `.ph-`): every list of players is built with `phWho(p, more, extra)` inside a button with the class `ph-row`: badge, then name and
  verdict, then position, price, next match and tag. The tag moved to the second line so nothing wraps at 390. The club's letters (`.ph-cl` in `rowSub`) are hidden only while a badge is there. Faces only where the club is
  already known or one player is the subject: a club's Players tab (`phMate`), the player page (`phPlayerHead`), the talisman, the captain cards, Compare. The live page keeps its colour dots: it redraws every 30 seconds.
- **Photos on the pitch**: `LOOK.shape` = "photo" (Settings > Appearance, or the pitch's ⋯ menu); shirts are the default. `phKit(p)` draws either. Nothing may cover a face: test group "photos on the pitch" measures it.
- Maps on Teams: badges are laid over the svg (`.ph-map > i`), not inside it, and don't take taps; the club's box underneath does.

### Replacing a player, and Squad > Picks

- **One sheet for both ways in** (module "v6.79: the best players to have", classes `.bp-`): `openTransferOut` (a move in the draft) and `openReplace` (a plan is on show). Both use `bpHead`, `pickRow`, `wkBoxes` and `boxKey`: change the
  look there, never in one of them. The header is always the player going out. `state.bpWk` = week | window, `state.bpSort` = pts | team | value (these replace `state.tqSort`; "To team" is now Sort > Your team).
- **Our pick is pinned first**, above a list ordered by points. In a plan it's the plan's own (`ourPick`), with "Your pick" or "Best swap" under it. In a draft it's the plan's buy if he can be bought, or else whoever adds most to the
  whole team after any hit, looked for among the 12 best over the window and the 8 best that week (a test checks him against everyone). If he isn't worth the transfer it says "We'd keep X". The list's order and the pick use different
  measures on purpose: don't make them agree.
- `swapJudge(outId, i)` is the trial replay that used to sit inside `openTransferOut` (money, hits, moves knocked out, gains, `whyNot`). Always call `done()` afterwards: it puts the replay cache back.
- **One note a row** (`playNote` first, then cost or money, then the bench, then the player's tag). Notes about the player himself carry a 1 in third place and are drawn as a tag (`.ptag`), as in every other list; notes about the move are plain text. Home clubs are in capitals in the week boxes and away clubs in small letters, so colour is never the only sign.
- **Picks** (`viewPicks`, `bpLists`, `openPick`): the ten with the most points for the weeks chosen, then "Good if they play" (`BP_FULL`): outside the ten, but a full match's points (`epf`, `bpFull`) would put them level with
  the fifth best, they're expected to score under 85% of that, they're regulars (`bpRegular`), and their chance of an hour is 40% to 75% (25% or more when fit, if they're injured or doubtful). `bpFull` counts a full match only in weeks
  he should be fit. Those cut-offs are judgement, not fitted. `epf` is missing for some players.
- While a plan that isn't saved is on show, Picks works from the plan's team (`bpPlan`, `bpTeam`) and a swap changes the plan (`data-bpswap`); otherwise it works from the draft. "I can afford" (`bpCan`) names who he'd replace and never
  suggests selling someone projected to score more over those weeks. The sheet checks everything else.
- `swapJudge`'s `net` takes off every extra hit the swap causes inside the window, later weeks included (`trial(c).cost`, `trial(c).late`). Use `net`, not `gainOf`, to say whether a swap is worth it.
- A link to it from anywhere: `data-bpgo="position:gameweek"` (or `:all`), or `bpLink()`. Test groups "the same sheet either way" and "best picks".

### Squad > Team tells you what to do

- **One answer** (module "v6.79: Squad > Team tells you what to do", classes `.jt-`): a headline ("Make these 3 transfers", "Make no transfer"), one figure against waiting, the moves with photos and one reason each, the captain, "Save this team",
  then the pitch. Everything else is one tap away in the sheet "See other options" (`openOptions`, `optionsHtml`, `openMore(key)`). A new planner feature goes in that sheet, not on the page.
- **Words**: `choiceWords(facts)` still holds every headline and is tested on made-up facts; add a case with any new wording. It returns {head, short, say, extra, warn}: one quieter line at most. Under 1.5 points is "a small gain", under 0.5
  no figure is given. "It's a close decision" when a sale or buy came up in fewer than `SURE_SAY` (6) of 8 re-runs. These cut-offs are judgement, not fitted. Points here are always whole.
- **"No transfer" beside a plan that scores more**: `waitWhy` says why (a saved transfer's value, the 2-point and 1-point bars, or later weeks counting less) and `otherSay` does the same for the other plans. Never print the other plan's bigger
  figure without that reason: "+2.6" beside "make no transfer" looked like a fault.
- **Your own captain** (`openCaptain`, `setPlanCaptain`, `res.capPick`): Change beside the captain offers others from the plan's eleven. He stays when you change a player or save. The solver never sees him.
- **After you save** (`RULES.saved` = {gw, ids, chip, at}, `savedWeek`, `savedHtml`): the next visit opens on "Your 3 transfers are saved" and "Check again", for as long as the draft still holds that team. It asks to check again when the
  numbers, or something you set, have changed since. Home, the Captain page and "Your saved team" all use the saved team (`teamNow`), never the squad from before the moves.
- **When you've asked for something** (keep, never buy, a move of your own): the answer is compared with the first one from before you asked (`notePick`, `firstPick`, `FREE_PICKS`), and "You're keeping X. Undo" sits under it (`jtKept`).
- Draft names show only when there are two or more drafts: use `draftName()` and `savedWord()`, not `RULES.name`. No Sell badges on the pitch: they argued with the plan.
- **Home** repeats the headline: `homeHead(res)` returns {head, say}. `RULES.result` without `say` is from an older version and isn't shown.
- **Why the solver's own pick leads** (712 saved decisions, three seasons, research/planner/README.md): no rule for choosing between close plans beat it over six weeks, and taking fewer transfers because it's close did worse. So no second tile and no
  "Close call". The one exception, `first` in `secondPlan` (a plan with fewer points costs that gains more this week and is about level), also gained nothing measurable: it stays, but can go.
- Gone: the tiles, the "More" folds, the status line, `edgeOf`, `choiceTiles`, `movesPanel`, `actHtml`, `moreFold`, `bestWords`. `.pq-` classes left are used inside the sheet.

### Fixtures, Calendar and Matches

- Module "v6.79: Fixtures, Calendar and Matches with club badges", classes `.fj-`. `fjOpp(id, size, on)` is the only way to draw an opponent there: badge or letters, never both; the box carries the full name in its aria-label.
- **Calendar** (`calData`, Fixtures > Calendar): rest is the full days between two UK dates, and 2 or fewer is short. Gaps after `cups_to` are dotted, because cup rounds aren't drawn yet.
  A short rest before the first day shown counts too, and that match has a purple edge (`.tight`).
- **Odds that moved** (`oddsMove`): compares `book.was` with today's in whole points: 3 or more on a card, 1 or more on the match page.
- **One line about the data** on every page (`pendNote`, `freshness`): which matches aren't in the numbers yet, and how old they are.
- All 20 clubs fit on one screen at 604 x 1300, with about 1 px to spare in Both: check it after any change to the header or the rows. The "Best for" sort in Both is gone.

### Tested and rejected: past odds for weeks 2 to 6

- Club strengths worked out from earlier matches' odds, mixed into weeks 2 to 6: 24 combinations, three seasons (89 deadlines), settings always from the other two seasons. Squared error on players owned by 1%+ +0.015 (se 0.008), worse: 2024/25
  +0.056, 2025/26 -0.012, 2026/27 -0.020. Best squad -1.2 points a week (se 0.6). No setting was better in all three seasons. A second, separate rebuild agreed.
- The most it could ever give is small: with each later match's own pre-match odds, which nobody has in time, squared error improves by only 0.011 (se 0.011). It's the club strengths that are wrong, not the goals level; Manchester City were about
  half of 2024/25's loss. Real early odds for later weeks are still used when a bookmaker has them. Low priority to try again.

### Clearing up

- About 40 unused functions from v6.0 to v6.78 and about 180 unused styles were removed, including every "Old" copy. If an earlier note names a function you can't find, that's why.
- Test groups: "badges and photos", "photos on the pitch", "the same sheet either way", "best picks", "the picks keep to the facts", "the headline", "your own captain, and what's saved", "keeping someone, and comparing with the first answer", "every way off the Squad page", "size of the Squad page", "calendar".
- Pictures were checked in a desktop browser at phone sizes only, not on a real phone or in Safari. README screenshots are still old ones. Service worker cache fpl-lab-v33.

## Changes in v6.80 (Squad > Team: the pitch first)

Charles asked for the solver under the pitch, photos on the team, why each player is picked with the next best beside him, and options that look like buttons. The model and the solver are unchanged.

- **Order** (`plannerPage`, `askLow()`): with an answer on show (a plan, or a saved team) it's `#jtbar` (the headline in a line, `barHtml`; hidden from 1000px), the pitch, `#askrow` (the answer), `#jtways` (the choices). Before that the question
  stays on top. `drawBar()` and `drawWays()` must be called wherever `#askrow` is redrawn (`drawPlans` and `drawHead` do).
- **Each move is a row** (`jtMove`, `jtList`): who goes and comes, one or two sentences on why (`jtReason`, `buyWhy`: only facts already on the page: place among his position, penalties, good matches, who pays for whom), and "Or pick" (`altsFor`, `altsRow`):
  up to two others, within `ALT_FAR` (5 points), from the same worked-out rows as the replacements sheet, so they can be bought. A tap swaps him in, with Undo. `capWhy` does the same for the captain. The figure on the button must be the one the page
  gives after the tap: the quick gap can be 2 to 4 points out, so `settleAlts` solves the later weeks again for each (`set.low`, the last jobs in the queue) and the button says "comparing…" until then.
- **Safer or bolder** (`planCards`, `riskSay`, classes `.rks`, `.rk`): three big choices on the page, each with what it would change this week, always beside the plan on show: name every sale, and say why when it scores more than Balanced. Safe and Aggressive are solved only once that part of the page is on screen
  (`seeRisk`, an IntersectionObserver on `#pqrisk`: redraw what's inside it, never replace the node).
- **Other options** (`waysList`, `wayBtn`): other plans, Best picks, all six weeks, Rules and chips, More tools (the old "See other options" sheet, `#jtopts`). A tap that changes the plan goes up to the new answer (`toAnswer`).
- **Photos are the default on the pitch** (`LOOK.shape`; saved settings without `v: 2` are moved to photos once). Shirts: Settings > Appearance.
- "Hold" on a player this week's plan sells now reads "Plan sells" (`verdictPill`), because "Hold 99" beside a plan selling him looked like a mistake.
- `backTo` knows `.jt-h` and `.jt-ok`: a background redraw used to drop the keyboard's place after Save. Service worker cache fpl-lab-v34.

## Changes in v6.81 (Squad > Team: a button for each tool)

Charles found "More tools" (one sheet, a dozen folds) cluttered and the "What should I do" block too big. The model and the solver are unchanged. This replaces the parts of v6.79 and v6.80 about "More tools", "See other options" and the question above the pitch.

- **Order, always**: `#jtbar` (only once there's an answer, or while working), the pitch, `#askrow`, `#jtways`. The question is one slim row under the pitch (`.jt-q`), and "Working it out…" is the same size, so nothing jumps. `askLow` is gone.
- **`#jtways`**: Safer or bolder, Other plans (`plansList`, hidden when there are none), Tools (`toolsList`, one `.tlb` button each). There's no "More" button: a new tool gets its own button and sheet, or doesn't go in.
- **Sheets** (`TOOLS`, `openTool(k)`, `[data-tool]`): weeks, why, compare, avg, check. Each entry returns [title, one line, html], or null when it needs a plan. No folds in them. `refreshOptions()` redraws the open one in place, and closes it if its plan has gone. Parts are `part(key, …)` with `data-fold="key"`.
- Every player, week by week is now a switch inside "All six weeks" (`state.wkAs`), not a page view; `planView` is only "plans" or "if". The weeks slider and "Plan from GW20 instead" are at the top of Rules (`openRules`).
- Tests: `optFold(pg, key)` opens the right tool by itself (`TOOL_OF`). Two tests failed only on GitHub's slower machines after v6.80: a made-up plan set needs `low: []`, and a tap must look for its button again if the page redrew it. Service worker cache fpl-lab-v35.
- **Build a plan around him** (`planAround`, `askedFor`, `askedFacts`, `withoutPick`, `askWithout`): the button on a player's sheet in Picks. It's an ordinary buy-by rule (Keep, for someone you own) and a solve; the headline is then "With Palmer: 3 transfers", never an order. The line under it compares with our own pick without that rule, solved in the background; `askWithout` must be called wherever such a plan comes on show, or the page says "Comparing…" for good. "In our own pick too" needs him in that plan by the week asked for, not just the same moves this week. A rule's `ban: 1` means he goes back to Never buy on "Plan without him". Only the solve he was asked in may put the rules back (`NM_UNDO.around`).
- **Rules and chips** (`openRules`, `ruleRow`, `rulesFound`, `ruleOn`): chips first, only players with a rule, one search for everyone, the rest under Fine-tuning (`state.ruleMore`). `render()` redraws it while `#ruleq` is on the sheet: don't go by its title. On phones a row's name sits above its buttons.
- **Small gains are an offer** (`may` in `choiceWords`): under 1.5 points against waiting it's "3 transfers, only if you fancy them", with the price if it costs points. The same moves must read the same wherever they appear (captain changed, another plan). Safe and Aggressive say "Your safe plan: 2 transfers". The solver still leads with the same plan: replays showed that making fewer moves because it's close does worse.

## Changes in v6.82 (Plan and Solver apart, Check my plan, your minutes)

Charles plans by himself and wants the solver as a second opinion, so Squad > Team became two tabs, and he can now set a player's minutes. The model and the solver's maths are unchanged. This replaces what v6.79 to v6.81 say about one page for both.

- **Plan** (`state.squadView` "mine", `plannerPage`) is always the draft: `planTiles` (free transfers, bank, chip), the pitch, `myMoves`, Undo, the average team. **Solver** ("solver", `solverPage`) is the answer, its pitch folded behind "See it on the pitch" on phones.
  `planShown()` is the solver's plan on its own page and null everywhere else: never draw `state.exact` on Plan.
- **The solver doesn't read the draft's moves** from its first week on (`soloRules`); earlier ones count as made. `planSig` leaves them out too. Rules and chips do count. "Use this in my plan" says what it would replace.
- **Undo** (`draftChange`, `undoLast`, `undoList`, `clearDraft`): every change to the draft goes through `draftChange`. History lasts while the app is open.
- **Check my plan** (`checkPlan`, `checkNow`, `checkWords`, `checkHtml`, `checkFix`): this week's team as you have it with the later weeks solved, against the solver's own plan, on the same measure. Under a point is level. It offers one change at a time, and goes stale with `planSig`.
  A Wildcard week's moves are tried one by one too (`replaceRows(…, {wild: true})`). When only the chip differs (`chipOnly`), that's what it says and offers. `via`: a player he sells in another move is kept, not bought.
  `broke`: his plan breaks his own rule, so that's why it's ahead. A line-up's gain includes our captain. It always uses Balanced: “See our plan” (`data-ourplan`) opens that one and switches the style to it.
- **Links and messages**: `landOn(d)` scrolls to what a link between the tabs promises (`data-tocheck` for the check). `noteUndo()` hides an older message with Undo, so its button can't undo something newer; captain, vice and swaps
  have their own. Transfer on a later week of the Solver pitch names every move of yours it replaces (`jtOverAll`).
- **Your minutes** (module "v6.82: your minutes", classes `.mnw`, `.mn-`): `minsBox(p, week, ctx, open)` is the slider, open on the pitch sheet and player page, one folded line in Picks and Transfer out; a solver plan's player opens his page instead. Nothing is
  saved until you let go. Store `fpllab.mymins.v1` (`MY_MINS`, shape checked by `myMinsShape`): a figure for one gameweek, or every week. It is NOT the owner's Minutes check (`MINS`): it counts in full, never leaves the device, isn't in `sendList`, and wins
  for the same week. Kept by "Forget my team", removed by the full reset.
- **Applied last** (`applyMine`, called by `applyMinutes`): it overwrites `ep`, `ep_long`, `sim`, `next`, `haul`, `av`, `hand` and the rest in `MINE_KEYS`; our own wait in `p.mine0` and `dropMine` puts them back first. Overwriting another field means adding it
  to `MINE_KEYS`. `p.my` = {m, q, ours, site}. `oursAt(p, i)` is our own figure whatever he has set, without the Form or Home/away view; `inView(p, i, x)` puts a figure into the view on show. `p.ep_orig` must come from `p.ep_raw`, never `p.ep`.
- **Use the right reader**: `siteHand(p)`, not `p.hand`, for the published answer in any Minutes check code; `p.hand.mine` marks his own. `siteEp(p, i)` for anything that must stay ours: the average team, `gapReasons`, What changed.
  The forecasts, eleven and captain saved for the accuracy record use `ours[i].e`. In the Minutes check, `asOurs(p)`, `mckHour(p)` and `mckWk(p)`. `hourAt(p, i)` for the chance of an hour. `minsMark(p)` is the one ✎ sign; `minsNote()` the line on Plan, Solver, Picks, Captain and Home.
- **Minutes to points** (`pointsFor`, `hourFor`, `MIN_HOUR`, `MIN_SUB`, `hourShare`): exactly our points at our minutes, `epf` from 88 up, 0 at 0, never falling. Minutes are an average, so 44 can mean starting half the time: the chance of an hour follows the curve our own model
  gives (470 players, GW17) and carries the playing points, clean sheets, saves and DEFCON; the rest grows with minutes. Haul, blank and 4+ chances (`FULL_HAUL`, `FULL_OVER2`, `FULL_RET`) are fitted to the simulations of regulars, one gameweek's worth: a guide.
  None of it is tested against results.
- **When it ends** (`clearMyMins`): a gameweek's figure with the gameweek; all of a player's when FPL newly has him injured, suspended or away, with a note until OK. Changed news only asks "Still right?". Someone who can't play this week stays at 0; a later week he's ruled out of counts only when that week is set by itself,
  and the slider then opens on the week he's back.
- **One week or every week** (`mnSet`, `setMyMins`): changing one week keeps the every-week figure for the others, except on the first week it covers, where “GW17 only” means the rest go back to ours. After a deadline, Every week starts with the
  next gameweek (`from`) and the locked one keeps what it had.
- `planSig` and the chip plan's key include the minutes only when some are set, so plans from before aren't dropped. Verdict changes and outcome checks skip players with his own minutes.
- **Known limits**: team-mates' points don't move; "why" reasons and the engine's text are still ours; beyond six weeks a full match is estimated; the slider moves in fives. Not tried on a real phone.
- Test groups "check my plan", "check my plan: chips, rules and the words", "between Plan and Solver", "your minutes: ..." and "your minutes and the owner's check". Service worker cache fpl-lab-v36.

### Model 2027.01-a (rested in a quick turnaround)

- **Why**: Solio had João Pedro at 4.9 for GW19, we had 3.2 (6.2 for a full match): we gave him a 40% chance of an hour. He'd been rested in GW18, three days after starting.
- `USE_MINUTES_REST`, `rested_last`, `MINUTES_REST`: an outfield player who played an hour, then within `REST_GAP` (4.2) days began on the bench and got 30 minutes or fewer, while fit. Full effect next week, then `REST_FADE` (0.6) of it each week after (`rest_later`).
- **Evidence** (settings from the other two seasons): 381 cases, we said 38% for an hour, 47.5% happened, now 48%. 2023/24, never used before, agrees (said 34%, did 43%, 242 cases).
  **Points accuracy didn't measurably change** (owned by 1%+, squared error -0.0011, se 0.0017; this season slightly worse), nor did picked teams: call it a minutes correction, never “more accurate points”. João Pedro 3.21 -> 3.75.
- `MINUTES_COEF["rest"]` and `CROWD_COEF` were refitted with their NOT_LAST twins. `OWN_MINUTES` and `FLAG_CHANCE` weren't: do them with the end-of-season refit. The planner's season replay wasn't re-run. Check the 29 players it moved in GW19 afterwards.
- Tested and left out: fewer minutes for starters with another match within 4.2 days; players who started both games of a quick turnaround.

### The name stays FPL Lab (1 Jan 2027)

- Charles looked at other names and decided to keep FPL Lab. Don't rename anything.

### Team news and X (researched 1 Jan 2027)

- **Built, research only**: `engine/news_watch.py` (update.yml, after flag_watch) saves `research/news/gwN.json` and scores it in `report.md`. Touchline Wire's injury list is FPL's own list (its `news` field is FPL's line: never score it), but a few
  players also have `gemini_intel`: a chance of playing an AI took from a news article. Only those are saved: their chance, FPL's and the article's site. Never save or print the quote, summary or address.
- **Expect little**: on the first real reply, 6 of 107 players had an article and 3 differed from FPL, so the 100 differing cases we want could take most of a season. It only lists players FPL has flagged, so it can't say whether a fit player will
  be rested, which is most of our doubt (João Pedro). That needs reading press conferences ourselves (version 2: a language model, a few dollars a month, Charles's key and his yes).
- “Find news on X” (`newsLink`) beside the minutes slider and in Minutes check: a Google News search for the last week, so a person can read it and set the minutes.
- X: no. Paid by the post (about $60 a month for 40 accounts, our estimate), scraping banned, and leak accounts can't be checked. Press conferences: yes, as facts with a link, never copied quotes (copyright, and this repository and its logs are public).

## Changes in v6.83 (model 2027.01-b: how soon injured players come back)

- **Why**: Charles asked for older seasons (vaastav/Fantasy-Premier-League, linked by a user). Six more seasons with weekly injury flags were rebuilt from that repository's git history. More seasons in the minutes model
  gained nothing; what they showed was how slowly injured players return. Method and everything rejected: `research/older-seasons/README.md`.
- **`RETURN_SHARE`** (+ `_NOT_LAST`, `USE_RETURN_SHARE`, passed to `availability` as `back`): weeks two onwards for FPL's "injured" and "doubtful" only. No return date: 18, 34, 50, 64, 75, 82, 92, 100% of his normal chance (was 25, 50, 75, 100).
  With a date, by days from it to his club's match: 20% in the last fortnight before it, 59% on days 0 to 3, 77% to day 7, 98% to day 14, then 100% (was 0, then 85% for good); a double is judged match by match. The coming week only changes for someone FPL expects back by then: the same shares while the date is ahead, and `due` (30%, was 85%) once it has come and he's still
  listed as injured, because few of those play (41% over nine seasons, 753 cases; 8% in the last three, 81). Bans, players away and everyone else's coming week are as before, and so is
  FPL's own figure for the simple average (no `flags` or `back`).
- It still projects everyone "as if fit" (`USE_AVAIL_DECAY` stays False): the shares are measured against fit players the same number of weeks ahead.
- **Evidence** (three seasons, settings from the others, weeks 2 to 6, owned by 1%+): squared error -0.0229 (se 0.0046), 66 of 86 weeks, all three seasons; average miss -0.0035 (se 0.0012). The 20% and the 30% are judgement between all nine seasons and the recent ones, so they did see the scored seasons; with the nine-season figure (28%) for the
  fortnight the gain is -0.019, still all three seasons. The coming week hardly changes (a few rows), so FPL Bench's figures stand.
- **Rested fix** (`rested_last`): two matches in one gameweek no longer count as a rest. Only matters after a double: 13 coming-week figures in three seasons.
- **In the app**: `p.av` in a later week can now be any share, not just 0 or 1. To ask whether FPL still has him out that week use `notBack(p, i)` (or `ruledOut` for your own minutes), never `av === 0`.
- **Your minutes beyond six weeks** (`oursAt`): a full match is estimated from weeks scaled up by `p.av`; without that, a long-term injured player set to 90 minutes came out as the best Triple Captain at 14 points.
- **When comparing model versions, give both the same inputs**: an older baseline without bookmaker odds made half the coming-week figures look changed. And never run two engines at once on one `--cache` folder: one read a half-written file and the
  safety net stopped it.
- **Planner replay** (`decisions.js`, 21 squads, 89 gameweeks, chips off): new minus old -0.01 points a week (se 0.35), so no gain and no harm; neither version ever bought an injured player. Call this better projections, not better plans.
- Service worker cache fpl-lab-v37.

## Changes in v6.84 (the live page, closer to LiveFPL)

Charles sent LiveFPL screenshots and chose all three of our own mock-ups. Scoring and the live rank are unchanged.

- **Breakdown in the feed**: each player has `x`, FPL's own account by match: [match, code, value, points, ...], codes in `CODES` (`breakdown()` in worker/src/live.js and engine/live.py: change both together, a test compares them).
  Our own bonus isn't in `x`. Feeds without `x` still work: the sheet shows his total and says the breakdown is missing.
- **My rank** (`liveRankView`): `liveVerdict` gives Green arrow / Red arrow / No change from the points you're clear of your old rank (`c.hold`); nothing before the first kick-off. Then the team on the pitch (`livePitch`, `liveCell`, classes `.lt-`),
  what moved your rank, and "Still to play" in a fold.
- **Tap a player** (`data-lwp`, `openLivePlayer`, `livePlayerHtml`, `livePoints`, classes `.lp-`): the rows always add up to his points; anything FPL hasn't explained yet is its own row. `drawLivePlayer()` refreshes the open sheet when scores change.
- **Leagues** (`data-lwteam`, `state.lwOpen`, one open at a time, `rivalHtml`): `rivalMoves` (read from `entry/{id}/transfers/` only when opened, kept in `LT.tr`; `netMoves` joins chains, so a Wildcard shows only what changed),
  `rivalDiff` (the two columns differ by exactly this week's gap, captains and hits counted), and their team. In a league over 500 the place is from before the gameweek and says "before".
- Test groups "live points, line by line" and "live, a rival's team". Service worker cache fpl-lab-v38.
