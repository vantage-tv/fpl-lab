# FPL Lab: setup guide

Your own FPL projections app, with the reasoning behind every number. A script
pulls fresh data several times a day, runs the model, simulates every player's
gameweek, checks its own accuracy, and publishes the app to a free website on
GitHub Pages.

## Where the data comes from

- **FPL Core Insights** (github.com/olbauday/FPL-Core-Insights): the official
  FPL data plus match stats, every shot with its location, body part and
  situation, and cup and European minutes. Refreshed at 07:30 and 17:30 UTC.
  Please credit it if you share the app.
- **The official FPL API**: on every run, prices, ownership and injury news are
  overwritten with live values, and your own team is imported if you've set
  your team ID.

## What's in here

- `engine/fpl_engine.py` is the model. It rates every team, builds shot-zone
  profiles, models rotation around cup and European games, projects every
  player for 6 gameweeks, simulates each player's next gameweek 3,000 times,
  writes the explanations, backtests itself against FPL's own projections,
  and writes `site/data.json`.
- `site/index.html` is the app.
- `site/vendor/` holds the HiGHS optimiser (MIT licence) that the exact transfer solver runs on, in your browser.
- `site/history/` holds the projections saved before each deadline. The live
  accuracy log scores these once each gameweek is played. Keep this folder.
- `.github/workflows/update.yml` tells GitHub to rerun everything on a schedule.

## Extra free sources (no setup needed)

Every GitHub run also tries these. If one is unreachable, the run carries on
without it and the Model tab lists what was used.

- **Last season's FPL Core Insights data**: starting points for every returning
  player and team, and a full-season backtest used to tune the Lab score.
- **football-data.co.uk**: referee records (penalties, cards) and closing odds,
  used to set how much weight the bookmakers get. The site allows automated
  downloads twice a week at most, so `engine/football_data.py` counts them in
  `research/football-data/log.json` on the main branch before each one. Never
  delete that file, and never add another download from that site.
- **Top 500 managers' squads** from the official FPL site, sampled once per
  gameweek and saved in `site/history`, for elite ownership and captaincy.
- **FPL's official set-piece notes** for each club.

ClubElo and Understat are switched off: Elo made this season's predictions
slightly worse, and Understat blocks automated requests.

## Put it online (about 10 minutes, easiest on a computer)

1. Create a free account at github.com.
2. Click **New repository**. Name it `fpl-lab`, set it to **Public**, tick
   **Add a README file**, and create it.
3. Click **Add file > Upload files**. Drag in the `engine` folder, the `site`
   folder (including `site/history`) and `requirements.txt`. Commit.
4. The workflow file is in a hidden folder, so add it by hand: click
   **Add file > Create new file**, type `.github/workflows/update.yml` as the
   name, paste in the contents of that file from this zip, and commit.
5. Go to **Settings > Pages**. Under **Source**, choose **GitHub Actions**.
6. Go to the **Actions** tab, click **Update FPL data**, then **Run workflow**.
7. Your app is at `https://YOUR-USERNAME.github.io/fpl-lab/`. Add it to your
   phone's home screen from Safari's share menu.

## Let visitors load their own team (Cloudflare Worker, free)

The site is public, so nobody's team is published in `data.json`. Each visitor
types their FPL ID into the app (Home, Squad or the settings page) and their
own squad, bank, free transfers, chips, mini-leagues, season review and live
score load on their device. FPL's API doesn't let other websites read it from
a browser, so the app asks a tiny relay, a Cloudflare Worker in `worker/`, which
fetches only these public, read-only FPL pages: a manager's entry, history,
transfers and picks, and league standings. It caches each reply for five
minutes and stores nothing else. Cloudflare's free plan allows 100,000 requests
a day; loading a team takes about six, and each league opened about three.

One-off setup (about 10 minutes):

1. Make a free account at dash.cloudflare.com. Your **Account ID** is on the
   right of the Workers and Pages overview page.
2. My Profile > API Tokens > Create Token > use the **Edit Cloudflare Workers**
   template > Continue > Create. Copy the token (it's shown once).
3. In GitHub: Settings > Secrets and variables > Actions > **Secrets** tab.
   Add `CLOUDFLARE_API_TOKEN` (the token) and `CLOUDFLARE_ACCOUNT_ID`.
4. Actions tab > **Deploy FPL proxy, connector, site relay and timer** > Run
   workflow. When
   it finishes, its log shows the Worker's address, something like
   `https://fpl-lab-proxy.<your-name>.workers.dev`. Open
   `<that address>/health` in a browser: it should say `{"ok":true,...}`.
5. Settings > Secrets and variables > Actions > **Variables** tab. Add
   `FPL_PROXY_URL` with that address (no slash at the end).
6. Run **Update FPL data**. The app now offers "Load your FPL team".

The Worker only answers this site. If you add a custom domain, add it to
`ALLOWED_ORIGINS` in `worker/wrangler.toml` (comma-separated) and the Worker
redeploys by itself when that file changes on `main`.

**Rate limit.** `worker/wrangler.toml` turns on Cloudflare's free rate limiting:
60 requests a minute per visitor, far more than one person needs. Anyone above
it gets "Too many requests just now" for a minute. Delete the `[[ratelimits]]`
block to switch it off.

**Live scores.** The same Worker answers `/live.json`: every player's live points
with provisional bonus, for everybody. One small Durable Object (`LiveGame` in
`worker/src/live.js`, free plan, made by Cloudflare on the first deploy) reads
FPL at most every 30 seconds while matches are on, however many people are
watching, and keeps the last good copy if FPL goes down. Nothing to set up. Each
phone on the live page asks twice a minute, and every ask counts towards the free
plan's 100,000 requests a day for all the Workers together: roughly 750 hours of
watching a day, or about 80 people with the page open through a nine-hour match
day. Past that Cloudflare turns away every request until midnight UTC, and the
site itself goes down too, because `fpllab.co.uk` is also a Worker. There's a
brake: once the relay has had 30,000 requests in a day, phones are told to ask
once a minute, from 50,000 every two minutes and from 70,000 every five (`BUSY`
in `worker/src/live.js`). It makes running out much less likely but can't rule it
out. Look at Cloudflare > Workers & Pages on busy match days; the Workers Paid
plan removes the daily limit. These requests don't count towards the rate limit
above.

The live overall rank also needs `site/ranksample.json`, an anonymous sample of
about 2,000 managers' teams. The data run an hour after each deadline makes it
(`engine/rank_sample.py`, up to 9 minutes, once a gameweek); if it couldn't, the
first live run does. Look for "Rank sample" in the run's log.

**Visit counts (optional, cookie-free).** Cloudflare dashboard > Analytics &
Logs > Web Analytics > Add a site > enter the site's address > choose the
JavaScript snippet option. Copy only the `token` value from the snippet and add
it as a repository **variable** `CF_BEACON_TOKEN`. The next data run switches it
on; the About page then says visits are counted (no cookies, no tracking across
sites). Without the variable nothing is loaded.

`FPL_TEAM_ID` is still useful but optional: it only feeds your own deadline
notification (below) and is never published. Add it on the **Secrets** tab, not
as a variable: this repository's run logs are public, and GitHub hides secrets
in them but prints variables. If it's a variable now, add the secret with the
same name, then delete the variable. `FPL_LEAGUE_ID` is no longer used.

FPL doesn't publish selling prices; the app works them out from your transfer
history (what you paid plus half of any rise, rounded down).

## AI connector (Claude, ChatGPT), free

`mcp/` is a second Cloudflare Worker: a remote MCP server that lets AI assistants
read FPL Lab. Anyone can add it to Claude (Settings › Connectors › Add custom
connector) with `https://mcp.fpllab.co.uk/mcp`; no login. Tools:
gameweek overview, find players, player details, compare players, captain picks,
fixture run and my team (by FPL ID, read from FPL on the spot, nothing stored).

It reads `site/mcp.json`, which the engine writes after data.json (about 0.7 MB,
public projections only). It's deployed by the same workflow as the relay
(**Deploy FPL proxy, connector, site relay and timer**), or by hand from the `mcp` folder with
`npx wrangler deploy`. `SITE_URL` in `mcp/wrangler.toml` is the site it reads from. Free plan: 100,000 requests a day shared with the relay, and a
rate limit of 30 a minute per user.

## Custom domain

The live site is at **https://fpllab.co.uk** (bought on Cloudflare, Dec 2026).
GitHub Pages still builds and hosts the site; a small Cloudflare Worker in
`site-worker/` (`fpl-lab-site`) serves it at the domain:

- `fpllab.co.uk/anything` fetches `vantage-tv.github.io/fpl-lab/anything`.
  Pictures and fonts are cached at the edge for 5 minutes and the page for one;
  `data.json`, `live.json`, `mcp.json`, `status.json` and `sw.js` are always
  fetched fresh. Browsers are told to check the page and the data on every
  visit, and get a tiny "not changed" reply when they have the latest, so a
  release reaches people the next time they open the app.
- `www.fpllab.co.uk` and the workers.dev address redirect to `fpllab.co.uk`.
- The domains are Workers custom domains (`routes` in `site-worker/wrangler.toml`),
  so Cloudflare makes the DNS records and certificates itself; nothing is set in
  GitHub's Pages settings and no DNS permission is needed on the token.
- The relay is at `api.fpllab.co.uk` and the AI connector at `mcp.fpllab.co.uk`,
  the same way.
- The github.io address keeps working; link previews, notifications and the live
  workflow use fpllab.co.uk (`og:`/`twitter:` tags in `site/index.html`, and the
  `SITE_URL` fallback in the workflows).
- Each page view counts against the Workers free plan (100,000 requests a day,
  shared with the relay and connector), roughly 10 requests per visit.

To move to another domain: add it to the account, change `routes` and `HOST` in
`site-worker/wrangler.toml`, `ALLOWED_ORIGINS` in `worker/wrangler.toml`, the
`og:` tags, `SITE_URL` in `mcp/wrangler.toml` and the workflow fallbacks, then
redeploy the three Workers.

## Bookmaker odds (optional, free)

Without any setup, the app has odds only from football-data.co.uk, read on
Friday afternoons and on Tuesdays before a midweek deadline, and never more
than twice in seven days. For odds on every run, get a free key from
the-odds-api.com (500 requests a month; each run uses 2, plus about 10 a day
in the last two days before a gameweek for goalscorer prices, so with the timer on
a busy month uses up to about 430) and add it under
**Settings > Secrets and variables > Actions > Secrets** as `ODDS_API_KEY`.
Odds are turned into expected goals and blended with the model for that
gameweek's fixtures, at a weight refitted against past closing odds on every run
(about half and half in December 2026). If the month's requests run out, the
last figures saved from football-data.co.uk fill in while they're under four
days old. Before each deadline the odds used are saved in
`site/history/odds_gwN.json` (goals and chances only, no prices), so the weight
can later be set from our own record.

## The timer (Cloudflare Worker, free)

GitHub's own schedule isn't reliable: in December 2026 it skipped or delayed
many runs, and the data was up to 21 hours old at a deadline. `timer/` is a small
Cloudflare Worker that wakes every 5 minutes and starts the runs when they're
due (all times UTC):

- **Data**: 02:05, 08:00 and 18:00; every hour in the last 12 hours before a
  deadline, then 90 and 40 minutes before it, and an hour after it.
- **Live scores**: every 15 minutes while a match is on.

GitHub's schedule stays on as a backup. It does nothing when the data is under
50 minutes old, and pauses in repositories with no activity for 60 days (the
weekly history saves count as activity).

The timer needs a GitHub token that can start runs in this repository and do
nothing else. Make it yourself, and never paste it into a chat, an email or a
file. One-off setup, about five minutes on a computer:

1. On github.com, signed in as the owner of the repository, open your picture
   (top right) > **Settings** > **Developer settings** (bottom of the left-hand
   list) > **Personal access tokens** > **Fine-grained tokens** > **Generate new
   token**.
2. Name it `FPL Lab timer`. Under **Resource owner**, choose the account that owns
   `fpl-lab`. Under **Expiration**, pick the longest you're offered and put a
   reminder in your calendar for a week before that date.
3. Under **Repository access**, choose **Only select repositories** and pick
   `fpl-lab` alone.
4. Under **Permissions** > **Repository permissions**, set **Actions** to **Read and
   write**. Leave everything else on "No access" (GitHub adds "Metadata:
   read-only" itself).
5. **Generate token**, and copy it. GitHub shows it once.
6. In the `fpl-lab` repository: **Settings** > **Secrets and variables** >
   **Actions** > **Secrets** tab > **New repository secret**. Name
   `TIMER_GITHUB_TOKEN`, paste the token as the value, **Add secret**.
7. **Actions** tab > **Deploy FPL proxy, connector, site relay and timer** > **Run
   workflow**. (This also needs `CLOUDFLARE_API_TOKEN` and
   `CLOUDFLARE_ACCOUNT_ID`, from "Let visitors load their own team" above.)
8. When it's finished, open the address in the log of its "Timer" step,
   something like `https://fpl-lab-timer.<your-name>.workers.dev`. It should say
   `"token_set": true` and list the next runs. Runs it starts appear on the
   Actions tab marked "workflow_dispatch".

If you'd rather not keep the token on GitHub: deploy the timer from your own
computer (`npx wrangler deploy` in the `timer` folder), then in Cloudflare open
**Workers & Pages** > `fpl-lab-timer` > **Settings** > **Variables and Secrets** >
**Add**, type **Secret**, name `GITHUB_TOKEN`.

**Messages when something is wrong.** If the `NTFY_TOPIC` secret is set (see
"Deadline reminder" below), the timer also sends a notification when the data is
over 14 hours old, over 3 hours old in the last 6 hours before a deadline, when
the connector's file or `status.json` is missing, when the site doesn't answer,
or when GitHub refuses the token. At most one message per problem every 4 hours.
Run the deploy workflow again after adding `NTFY_TOPIC`.

To stop the timer for good: in this repository on GitHub, **Settings > Secrets and
variables > Actions**, delete `TIMER_GITHUB_TOKEN` (otherwise the next deploy turns
the timer back on). Then in Cloudflare > **Workers & Pages** > `fpl-lab-timer` >
**Settings**, delete the Worker. To cut off its access at once, also delete the token
itself on GitHub (your own **Settings > Developer settings**).

Press **Run workflow** on **Update FPL data** any time you want fresh numbers, for
example right after a press conference. Until the timer is running, do that
about an hour before each deadline.

## Run it on your own computer

    pip install -r requirements.txt
    python engine/fpl_engine.py --cache .cache --team-id 1234567
    cd site && python -m http.server 8000

Then open http://localhost:8000.

## Rules this season (2026/27)

Two sets of chips (Wildcard, Free Hit, Bench Boost, Triple Captain); the first
set must be played before the GW19 deadline. Up to five free transfers can be
banked; extra transfers cost 4 points. £100m budget, three players per club.
Scoring values are at the top of `fpl_engine.py`; check them each summer.

## Deadline reminder on your phone (optional)

1. Install the free **ntfy** app (iPhone or Android) and subscribe to a topic name only you know, e.g. `fpl-lab-` followed by random letters.
2. In GitHub: Settings > Secrets and variables > Actions > Secrets > New repository secret. Name `NTFY_TOPIC`, value your topic name.

About a day before each deadline you'll get one notification: captain and vice, squad injuries and rotation risks, and price falls. Tap it to open FPL Lab.

## Minutes checked by hand, for every visitor (optional)

When you know team news our model doesn't, you can send your Minutes check answers to the site, from your phone.

1. In the app, open Settings (the gear), unfold Version and tap the app version five times. "Owner tools" appears. This only shows a button; it gives no power by itself. (Opening the site at `#owner` does the same.)
2. Open Minutes check, answer the players you know about, then tap "Send ... to the site". GitHub opens with a filled-in issue: sign in as someone who can write to this repository and tap **Create**.
3. About 10 minutes later the site has your answers for the coming gameweek. The issue gets a reply saying what was saved and closes itself.

Each list replaces the one before, so sending it again without a player takes him off. Answers stop counting at the deadline, when FPL's news about the player changes, or when FPL says he's out. `.github/workflows/minutes.yml` leaves issues from anyone else alone; `engine/minutes_check.py` has the rules, and `research/minutes/report.md` shows whether the answers beat the model. No secrets are needed. Under Settings > Actions > General, "Workflow permissions" doesn't need changing.

## Notifications for everyone (optional, off)

`push/` lets visitors choose phone notifications in the app's Settings: a
deadline reminder, news about their own players, and the gameweek review. It's
off until you set the repository variable `FPL_PUSH_URL`. The steps, all possible
from a phone, are in `push/README.md`.

## Live gameweek

The timer starts `.github/workflows/live.yml` every 15 minutes while a match is on; without the timer, GitHub's own schedule manages it only a few times a match day. It only does work while a gameweek is in progress, and takes a minute or two to reach the site. It writes `site/live.json`: every player's live points with provisional bonus, and which matches are over. Each visitor's device applies their own captain, chips and auto-subs.

## Install on your phone

Open the site in Safari, tap Share, then "Add to Home Screen". It opens full screen with its own icon and keeps the last data for offline use.
