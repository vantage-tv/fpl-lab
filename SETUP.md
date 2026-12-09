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
- **football-data.co.uk season files**: referee records (penalties, cards) and
  closing odds, used to set how much weight the bookmakers get.
- **Top 500 managers' squads** from the official FPL site, sampled once per
  gameweek and saved in `site/history`, for elite ownership and captaincy.
- **ClubElo** ratings, to rate promoted sides and set early-season starting
  points.
- **FPL's official set-piece notes** for each club.
- **Understat** season xG and xA, shown as a second opinion next to ours.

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
4. Actions tab > **Deploy FPL proxy (Cloudflare Worker)** > Run workflow. When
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

**Visit counts (optional, cookie-free).** Cloudflare dashboard > Analytics &
Logs > Web Analytics > Add a site > enter the site's address > choose the
JavaScript snippet option. Copy only the `token` value from the snippet and add
it as a repository **variable** `CF_BEACON_TOKEN`. The next data run switches it
on; the About page then says visits are counted (no cookies, no tracking across
sites). Without the variable nothing is loaded.

`FPL_TEAM_ID` is still useful but optional: it only feeds your own deadline
notification (below) and is never published. `FPL_LEAGUE_ID` is no longer used.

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
(**Deploy FPL proxy and connector**), or by hand from the `mcp` folder with
`npx wrangler deploy`. `SITE_URL` in `mcp/wrangler.toml` is the site it reads from. Free plan: 100,000 requests a day shared with the relay, and a
rate limit of 30 a minute per user.

## Custom domain

The live site is at **https://fpllab.co.uk** (bought on Cloudflare, Dec 2026).
GitHub Pages still builds and hosts the site; a small Cloudflare Worker in
`site-worker/` (`fpl-lab-site`) serves it at the domain:

- `fpllab.co.uk/anything` fetches `vantage-tv.github.io/fpl-lab/anything`.
  Pages files are cached at the edge for 5 minutes; `data.json`, `live.json`,
  `mcp.json` and `sw.js` are always fetched fresh.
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

Without any setup, the app reads the free weekly odds file from
football-data.co.uk (published on Friday afternoons for weekend games and
Tuesdays for midweek ones). For odds on every run, get a free key from
the-odds-api.com (500 requests a month; the app uses about 70) and add it under
**Settings > Secrets and variables > Actions > Secrets** as `ODDS_API_KEY`.
Odds are turned into expected goals and blended 60/40 with the model for that
gameweek's fixtures.

## Schedule

The workflow runs at 08:00 and 18:00 UTC every day, plus three extra runs on
Fridays for late team news and the weekend odds. Press **Run workflow** any time, for example right
after a press conference. GitHub pauses scheduled runs in repositories with no
activity for 60 days; the weekly history saves count as activity.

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

## Live gameweek

`.github/workflows/live.yml` runs every 15 minutes during usual match times and only does work while a gameweek is in progress. It writes `site/live.json`: every player's live points with provisional bonus, and which matches are over. Each visitor's device applies their own captain, chips and auto-subs.

## Install on your phone

Open the site in Safari, tap Share, then "Add to Home Screen". It opens full screen with its own icon and keeps the last data for offline use.
