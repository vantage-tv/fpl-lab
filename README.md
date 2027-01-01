<p align="center">
  <img src="site/icon-192-v2.png" width="96" alt="FPL Lab icon">
</p>

<h1 align="center">FPL Lab</h1>

<p align="center">
  <b>A Fantasy Premier League assistant that shows its working.</b><br>
  Projections built from every shot, every minute and every fixture, explained in plain English,<br>
  tested against what players really scored, and updated automatically every day.
</p>

<p align="center">
  <a href="https://fpllab.co.uk/"><b>Open the app</b></a> ·
  <a href="#what-it-does">What it does</a> ·
  <a href="#how-the-model-works">How it works</a> ·
  <a href="#how-accurate-is-it">Accuracy</a> ·
  <a href="SETUP.md">Setup guide</a>
</p>

<p align="center">
  <img src="docs/screenshots/01-home.png" width="200" alt="Home page">
  <img src="docs/screenshots/02-captains.png" width="200" alt="Captain choices">
  <img src="docs/screenshots/04-player-verdict.png" width="200" alt="Player verdict">
  <img src="docs/screenshots/09-squad-pitch.png" width="200" alt="Squad pitch and transfer drafting">
</p>

---

## What FPL Lab is

FPL Lab is a free web app for Fantasy Premier League managers. Every day it pulls the latest match data, rates every team, projects every player for the next six gameweeks, simulates each player's next match 3,000 times, checks its own accuracy against what actually happened, and publishes the results as an app you can open on your phone.

Three ideas run through it:

- **Every number has a reason.** Tap any player, team or verdict and you get the explanation in plain English: where his points come from, why his fixture is good or bad, and what would change the picture.
- **Every model choice is tested.** Nothing goes into the projections because it sounds clever. Ideas are tested on past seasons first, and the ones that didn't improve accuracy were left out (see [what was tested and rejected](#what-was-tested-and-rejected)).
- **Glanceable first, detail on tap.** Colours, numbers and one short tag tell you the answer at a glance; the full working sits one tap away.

It runs entirely on free services: GitHub runs the engine on a schedule, GitHub Pages hosts the app, and a small Cloudflare Worker lets each visitor load their own FPL team. It installs to your home screen like a normal app.

**Load your own team.** Enter your FPL ID (no password, no sign-up) and your squad, bank, free transfers, chips, every mini-league, your season review and your live score load on your device. Nothing personal is published, and your ID stays in your browser.

*FPL Lab is a fan-made project and isn't affiliated with the Premier League or Fantasy Premier League.*

---

## What it does

**Ask your AI assistant.** Add FPL Lab to Claude (Settings › Connectors › Add custom connector) or any assistant that takes a remote MCP address, with `https://mcp.fpllab.co.uk/mcp`, then ask “who should I captain?” or “look at my team, ID 123456”.

### 🏠 Home

Your gameweek in one place, ordered by what matters now: before the deadline it leads with your three decisions (captain, transfer, the most urgent alert), then your XI, your captain, your best transfer, alerts for your players and watchlist, chips when a window is close, and your leagues. During matches the live score comes first; after the gameweek, the review.

<img src="docs/screenshots/01-home.png" width="220" align="right" alt="Home page">

- **A greeting and your week at a glance**, with the deadline countdown.
- **Stacked cards in the order that matters this week**: your three decisions, your XI, captain, transfer (with a plain "worth doing" label and a hit check), alerts, chips and leagues.
- **Live** while a gameweek is on, checked every 30 seconds: your points with provisional bonus and auto-subs, an estimate of your **live overall rank** and what moved it, your **mini-league tables** as they stand with each team's chance of finishing the gameweek top, and every match with your players in it. Afterwards it turns into a **gameweek review**: your points, how your captain did against the best pick you had, and your best and worst players.
- **"How did we do?"**: last week's forecasts scored against what actually happened.
- **"What changed"**: verdict changes, projection swings, injury news and price changes since your last visit.
- **A watchlist and search**: star any player to follow him from Home, and find any player or team from the magnifier at the top.
- **A status strip** under the header that changes through the week: live scores, the final score, or the deadline countdown.

<br clear="right">

### 👑 Captain (its own tab)

<img src="docs/screenshots/02-captains.png" width="220" align="right" alt="Captain choices">

Swipeable cards answer one question: *what do you want from your captain this week?*

| Card | What it picks |
|---|---|
| **FPL Lab pick** | The model's best captain, on projected points |
| **The easy choice** | The captain least likely to let you down: the smallest chance of 2 points or fewer |
| **Ceiling** | The highest chance of a 10+ haul |
| **Gain rank** | A strong haul chance that few managers own, so a big week moves you up |
| **Top 500's pick** | What the best 500 managers are backing (their actual captains once the deadline passes) |

- Switch between **From my squad** and **Anyone**; if the best overall pick isn't in your team, it tells you.
- Each card shows a bar of blank, typical and haul chances from the simulations.
- The **captain compass** plots the top ten options by safety against haul chance, with dot size showing ownership.

<br clear="right">

### 👤 Players

<img src="docs/screenshots/04-player-verdict.png" width="220" align="right" alt="Player page">

- **Every player ranked and filterable**: by projected points, pick score, value, haul chance, xG, xA, box touches, DEFCON chance, price changes, top-manager ownership and more. Tap any sort again to flip it.
- **Quick views**: Differentials, In form, Due points.
- **Verdicts on every player**: **Buy, Watch, Don't buy** (or **Hold** and **Sell** for your own players), driven by a **pick score from 0 to 100**. The pick score is mostly how many points he projects over the next six weeks compared with a typical nailed player at his price, plus fixture timing, minutes security and ceiling. The weights were fitted on last season.
- **Calm rows**: name, verdict, position, club, price and the next opponent in a coloured box, with at most one tag, and only when it could change a choice (*Out: hamstring, 75% to play, May not start, 1 yellow from a ban, Due points, On penalties*).
- **DEFCON, past and next**: who has been earning the 2 points over any number of past gameweeks, one box a week, and the chance for the next match.

**Each player's page has four tabs, one question each:**
- **Overview** (should I buy him?): the verdict with its score ring, his expected points, his next six fixtures in five colours, what's for and against him, and better options at the same price. One fold holds the longer reading: where his points come from, what could move the number and how sure we are
- **Matches** (what has he done?): points and starts, a minutes bar for every gameweek, where his season's points came from, and every match to open
- **Fixtures** (when should I have him?): his points week by week, his best and lowest weeks, the ten matches after that, and rules for the planner
- **Stats** (are his numbers real?): his role, bars against others in his position (saves, goals prevented and clean sheets for keepers), a shot map, and the range of outcomes from 3,000 simulations

<br clear="right">

<p align="center">
  <img src="docs/screenshots/05-points-blocks.png" width="200" alt="Where his points come from">
  <img src="docs/screenshots/03-players.png" width="200" alt="Players list">
</p>

### 📅 Fixtures

<img src="docs/screenshots/06-fixtures.png" width="220" align="right" alt="Fixture difficulty">

- **Every club's next 1 to 10 gameweeks**: for **attackers** (goals the team is expected to score), for **defenders** (clean-sheet chance) or both, in five colours from great to very hard, with a key that gives the figures behind each colour.
- **When it turns**: *Easier GW20+* or *Harder GW20+* under a club's name.
- **Calendar**: every league, cup and European match for the next six weeks, club by club, with how many days’ rest each one gets.
- **Matches**: a card for each match with goals expected, clean-sheet chances, one win bar and your players, and a note when the bookmakers’ odds have moved. Tap it for the bookmakers, likely scores and the referee.
- **Swings**: who's getting easier or harder.
- **Referees** (penalty and card records) and **rotation** around cup and European games.

<br clear="right">

### 📈 Swings (Fixtures › Swings, with Fixtures and Form)

- Each team's **next few matches against its last few**, as coloured opponents side by side, and when it turns.
- **Heating up** and **cooling down**, with reasons.
- Attackers to get ahead of, and ones to think about selling.
- **Surprise runs**: teams beating the model's forecast, with how often that kind of run lasts.
- A **track record** of this season's calls.

### 🛡️ Teams

<img src="docs/screenshots/07-form-table.png" width="220" align="right" alt="Form table">

- **Team tiles**: attack and defence ratings, trend, next three fixtures and one plain FPL call (*Buy attackers, Buy defenders, Buy both, Wait, Avoid*).
- **Quality map**: club badges on attack against defence, in four zones (*Pick from both, Defenders only, Attackers only, Mostly avoid*), and the same clubs as a list.
- **Form map**: attack quality against recent trend, in the same style.
- **Expected table**: the points each team’s chances deserved against the points it has.
- **Form table**: real points as a bar, deserved points as a line, with **▲ Over / ▼ Under / Strong / Poor** tags, and *Best form, Due a rise, Due a fall* chips.
- **Luck table**: finishing and goalkeeping luck at both ends, as diverging bars.
- **Head to head**, set pieces, and a full page for every team.

<br clear="right">

<p align="center">
  <img src="docs/screenshots/08-quality-map.png" width="200" alt="Quality map">
</p>

### 🧭 New in v6.47

Team profiles with tabs and shot maps, each team's talisman, Triple Captain options for any player, a Teams slider for recent games with new-manager notes, an expected league table, xG leaderboards.

### 👕 Squad

<img src="docs/screenshots/09-squad-pitch.png" width="220" align="right" alt="Squad pitch">

- **Your team on a pitch**, in club-coloured shirts or with player photos, with captain, vice-captain and swaps, for any gameweek.
- **Draft transfers on the pitch**: tap a player, choose *Transfer out*, and pick from affordable replacements ranked by the points they'd add to your team. Free transfers, bank, hits and the points change update as you go. Plan several weeks ahead in separate drafts (A, B, C…).
- **The planner**: lock players, sell-by and buy-by rules, bans, chips and settings. An **exact optimiser** (the HiGHS solver, running in your browser) finds the best six-week plan around your rules and tells you what to do this week in one line: which transfers to make, who to captain, and how many points better that is than waiting. It says when a decision is close. Tap **Change** on any move for the other players, judged on your whole team; everything else (other plans, all six weeks, rules, chips, what-ifs) is behind **See other options**. It counts the bench by how often each sub really plays and skips moves worth under 2 points; both rules were tested by replaying two seasons (about +25 points over last season, give or take 16, and about +5 over 11 weeks of this one). It works in the background while you carry on, and proves its plan is within 0.05 projected points of the best available from the players it considers, unless it says it ran out of time.
- **Picks**: the best players to have in each position for one gameweek or all six, with photos and points week by week, then who else is good, and who would be good if they play.
- **Chips page**: the best week for each chip you have left, chosen together because you can only play one a gameweek. Weeks are compared as if the player stays fit, with a **risk-of-waiting** note alongside.
- **Health check, best XI, squad fixture grid and season review** (transfers, captains, bench points, rank).
- **Mini leagues**: every classic league you're in, in a dropdown. For each one: your rank, the points to catch the manager above, the leader's weak spot, threats (their players you don't have), your edge, and **"to get ahead"** picks few of them own.

<br clear="right">

### 📊 Model (the gear icon at the top)

<img src="docs/screenshots/10-model.png" width="220" align="right" alt="Model accuracy">

- **Accuracy**: this season and last, against FPL's own figure (a recent-form average) and a simple season average.
- **Captain picks by setting**, the live accuracy log and the biggest misses.
- **Data sources**: what was used in each run, and why anything wasn't.
- **Safety checks**: what every update had to pass before going live.
- **Every test** and what it decided.
- **Export and import your settings**, plus a glossary of every term.

<br clear="right">

---

## How the model works

<details>
<summary><b>Team ratings</b></summary>

Each team gets an attack and a defence rating from expected goals (the quality of every chance created and allowed), with recent games counting more, a quarter weight on actual goals, and an adjustment for who they've played. Ratings start from last season's figures, pulled a third of the way towards average, and this season takes over week by week: about 65% this season after nine gameweeks, rising to about 80% by the end. Home advantage is measured from the data each run (about 27% more goals at home in December 2026).
</details>

<details>
<summary><b>Player roles and points</b></summary>

Each player's share of his team's chances (non-penalty xG and xA) is measured from recent games and steadied towards a sensible starting point when the sample is small. Penalties go to the first-choice taker; while he's out or off the pitch they go to the next on FPL's list. Expected minutes come from a model, fitted on two seasons, of his chances of starting, coming off the bench or not playing: it uses his recent starts and minutes, his record this season and whether he's just back from injury, plus cup and European games either side and injury news. Clean sheets, goals conceded, saves, bonus, cards and **DEFCON** points are each modelled against the specific opponent. Players near a yellow-card ban (five league bookings by their club's 19th match, ten by the 32nd) have their projections lowered for the matches they might miss, using a booking rate tested on last season.
</details>

<details>
<summary><b>Bookmakers and referees</b></summary>

For the coming gameweek, bookmaker prices (via The Odds API) are turned into expected goals and blended with the model. The weight is refitted against past closing odds on every run; in December 2026 it was about half market, half model. Referee records adjust penalty and card chances for likely penalty takers.
</details>

<details>
<summary><b>Simulations and outcome shape</b></summary>

Each player's next match is simulated 3,000 times to give haul chance (10+), blank chance (2 or fewer), and the range of outcomes.
</details>

<details>
<summary><b>Lab points and the captain ranking</b></summary>

Lab points are the model's own projection. FPL's published projection was tested as an extra ingredient: it made predictions slightly worse, and straight after a haul it badly overrated players (forecasting 5.8 for players who went on to average 3.6), so it's never used there. Elsewhere the tuner re-checks it on every run and only uses it if it clearly helps (at least 0.01 points off the average miss, and more than chance would explain). At the moment it counts for 0%. For captains, plain projected points picked the best captains; a bonus for goals and assists gained too little to trust.
</details>

<details>
<summary><b>Future weeks</b></summary>

Weeks further ahead are projected as if each player stays fit. Injuries, suspensions and team news change them as the news arrives. Where waiting matters (chip timing and later transfers), a separate **risk-of-waiting** note shows how often nailed players weren't starting that far ahead last season, without changing the projection.
</details>

---

## How accurate is it?

FPL's own figure is a recent-form average: this season, a player's points a match over the last 30 days times his chance of playing, with no account of the opponent (last season it also moved a little with the fixture). So beating it means beating recent form. A plain season average is the tougher test, and it's below.

| | FPL Lab | FPL's own figure |
|---|---|---|
| **Average error per player, last season** (35 gameweeks) | **1.94 points** | 2.23 points |
| Gameweeks where FPL Lab was more accurate | **35 of 35** | |
| **Average error, this season** (GW4 to GW17) | **2.00 points** | 2.23 points |
| Gameweeks where FPL Lab was more accurate, this season | **14 of 14** | |
| **Captain pick, average points a week** (last season) | **7.1** | 5.2 (FPL's top pick) |
| **Captain pick, average points a week** (this season, GW4 to GW17) | **8.1** | 5.1 (FPL's top pick) |

Error by position, last season (the model before 30 December 2026):

| | Goalkeepers | Defenders | Midfielders | Forwards |
|---|---|---|---|---|
| FPL Lab | **1.86** | **2.14** | **1.83** | **1.96** |
| FPL | 2.17 | 2.40 | 2.10 | 2.20 |

How a plain average of each player's points compares: its typical miss is as small as ours or slightly smaller (1.94 last season, level with ours, and 1.98 this), because forecasting low suits that measure when most scores are 2 or less. FPL Lab does better where it matters for picking a team: putting players in the right order (0.48 against 0.38 last season, where 1 is perfect), fewer very big misses, and captains (7.1 points a week against 6.6).

These are backtests: the model is re-run as it would have looked before each deadline, using only the data available then. Fitted settings were tested on seasons they weren't fitted on, and last season's figures always use settings that never saw that season, so the model isn't marking its own work; the live app uses a fit on all three seasons. A live log also scores the forecasts actually saved before each deadline: over the first seven (GW10 to GW16) the typical miss was 2.08 points against FPL's 2.24, closer in all seven. Seven weeks is still a small sample.

### What was tested and rejected

| Idea | Result |
|---|---|
| Separate home and away strength in the projections | Worse on 369 matches; kept as an optional what-if view |
| Extra weight on the last four games | Worse on 370 matches; kept as an optional what-if view |
| Blending in FPL's own figure | No measurable gain (0% and 5% are within 0.001 points), so it counts for 0%; re-checked each run |
| A results-based Elo rating (like ClubElo) | Slightly worse than the xG-based ratings |
| A captain bonus for goals and assists | Under 0.5 points a week, too little to trust |
| FPL's extra assists for forwards in the projections | The two seasons disagree when a planner uses it, so it only shapes the chances of a big score |
| Counting every position's extra assists and pulling expected goals harder towards the average | As good for the coming week as what we use, clearly worse for the five weeks after |
| Heavier costs for yellow and red cards | Smaller typical miss but bigger large misses in both seasons |
| Boosting players rested in midweek | Worse; they simply lose the rotation flag |
| Momentum from short hot streaks | Teams beating their forecast over two games kept it up only 38% of the time |
| Scaling down the highest forecasts | Fitted on one season, it made the other season slightly worse in all six tests; the real cause was minutes, now fixed |
| Capping each team at 990 expected minutes (with the minutes model) | Pulled every forecast down (bias −0.1 a player) and squeezed big squads; switched off in v6.48 |
| Retuning six settings with 14 gameweeks (real-goal weight, team and player recency, style matchup, starting-point strength) | Every change within 0.002 points on both seasons, so the settings stay as they were |

---

## Data sources

| Source | Used for |
|---|---|
| **[FPL Core Insights](https://github.com/olbauday/FPL-Core-Insights)** | Every match and shot (location, body part, situation), touches, passes, DEFCON actions, cup and European minutes |
| **Official FPL API** | Prices, ownership, injury news, set-piece and penalty takers, fixtures, your team, your leagues, top-500 managers, live scores |
| **The Odds API** | Bookmaker prices for the coming gameweek |
| **football-data.co.uk** | Referee records, closing odds for calibration, backup odds. Read at most twice a week, and only worked-out figures are kept |
| **[Touchline Wire](https://touchlinewire.com)** | Predicted line-ups and team news, saved before each deadline to check against who really starts. Not used in the projections |
| **[FPL Historical Dataset](https://github.com/vaastav/Fantasy-Premier-League)** (Vaastav Anand) | Six older seasons, used once to measure how soon injured players come back. Not downloaded by the app |
| **Last season's data** | Starting points for teams and players, and the backtests |

Switched off after testing: ClubElo (no accuracy gain) and Understat (it now blocks automated requests, and was only ever a second opinion).

---

## Updates and reliability

- **Automatic updates**: the engine is due to run at about 02:00, 08:00 and 18:00 UTC, every hour in the last 12 hours before a deadline, 90 and 40 minutes before it, and an hour after it. Live scores come through the relay every 30 seconds while a match is on, with a 15-minute file on the site as the backup. A small Cloudflare Worker (`timer/`) starts the runs, because GitHub skips or delays many of its own scheduled ones. When only GitHub's schedule is running, expect one to three data updates on most days, and the backup file only a few times on a match day.
- **The age is on show**: the app says when its numbers were last updated.
- **Safety net**: every update must pass checks (enough players and fixtures, sensible projections, no impossible numbers, normal accuracy) before it replaces the live data. If anything looks wrong, yesterday's numbers stay up and the run is flagged.
- **Deadline reminder**: an optional phone notification the day before each deadline.

---

## Design

- **Mobile-first**: built for a phone and installable to the home screen. It works in Safari and Chrome, with an offline fallback.
- **Light and dark mode**, following your phone's setting.
- **Plain English everywhere**, with tappable terms explained in the glossary.
- **Colour that means something**:
  - green for good and red for bad;
  - the same five fixture colours everywhere, from great to very hard;
  - club colours on cards;
  - position labels (**GK** amber, **DEF** green, **MID** blue, **FWD** red);
  - and calm everywhere else.
- **Your data stays on your device**: your FPL ID, squad, drafts and rules are saved in your browser, with export and import to back them up. No accounts, cookies, tracking or ads; the font is served from the site itself. Player photos and club badges load straight from the Premier League's servers, which see the request as with any picture from another site; they belong to the Premier League and the clubs, and turning them off is one line (`PICTURES` in `site/index.html`).

<p align="center">
  <img src="docs/screenshots/11-home-light.png" width="200" alt="Light mode">
  <img src="docs/screenshots/01-home.png" width="200" alt="Dark mode">
</p>

---

## Under the hood

- **Engine**: Python (pandas, NumPy, SciPy) in `engine/fpl_engine.py`, run by GitHub Actions, writing `site/data.json`.
- **App**: one self-contained HTML file in plain JavaScript, with no framework and no build step, in `site/index.html`.
- **Optimiser**: HiGHS (MIT licence), compiled to WebAssembly and running in the browser.
- **Your own team**: `worker/`, a Cloudflare Worker that relays a short list of public, read-only FPL pages to the browser (FPL's API doesn't allow cross-site requests). The app works out selling prices, the season review and live auto-subs on the device.
- **AI connector**: `mcp/`, a second Cloudflare Worker that serves FPL Lab to Claude, ChatGPT and other assistants as a remote MCP server (`https://mcp.fpllab.co.uk/mcp`): seven read-only tools for the gameweek, players, comparisons, captains, fixtures and any team by FPL ID. It reads `site/mcp.json`, a compact copy of the projections the engine writes each run.
- **Timer**: `timer/`, a Cloudflare Worker that starts the data and live runs on time and can send a phone message when the data is old.
- **Hosting**: GitHub Pages, served at fpllab.co.uk by a small relay (`site-worker/`). **Cost**: free.

To run your own copy, see the **[setup guide](SETUP.md)**.

---

<p align="center">
  <sub>FPL Lab is an independent fan project. It isn't affiliated with or endorsed by the Premier League, Fantasy Premier League or any club. Player photos and club badges belong to the Premier League and the clubs.<br>
  Match data from <a href="https://github.com/olbauday/FPL-Core-Insights">FPL Core Insights</a> and the official FPL API. Projections are estimates, not guarantees.</sub>
</p>
