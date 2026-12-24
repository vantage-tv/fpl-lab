# Phone notifications

Visitors can choose three kinds of notification in the app's Settings, each with
its own switch, all off to begin with:

- **Deadline reminder**, 2 hours or a day before. With our captain pick from
  their team and anyone flagged.
- **News about your players**, when FPL flags one of them or his chance of playing
  drops.
- **Gameweek review**, when every result is in.

Nothing goes out from 22:00 to 08:00 UK time. Player news comes at most once a
day and three times in any seven days. Most weeks that's two or three messages
in all. Nobody gets the same one twice.

**It is off.** Nothing here is deployed and nothing shows in the app until the
repository variable `FPL_PUSH_URL` is set.

## Turning it on (about ten minutes, from an iPhone)

It costs nothing on Cloudflare's free plan. There are no keys to make: the
Worker makes its own the first time it runs and keeps them. You need
`CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` in the repository's secrets
already (see `SETUP.md`, "Let visitors load their own team").

1. In Safari, sign in at github.com and open the `fpl-lab` repository. If the
   menus below are missing, tap **aA** (or the **⋯** beside the address) and choose **Request Desktop Website**.
2. **Settings** > **Secrets and variables** > **Actions** > **Variables** tab > **New
   repository variable**. Name `FPL_PUSH_URL`, value `https://push.fpllab.co.uk`,
   **Add variable**.
3. **Actions** tab > **Deploy FPL proxy, connector, site relay and timer** > **Run
   workflow** > **Run workflow**. Wait for the green tick.
4. Open `https://push.fpllab.co.uk`. It should start `{"ok":true`. A new address
   can take a few minutes to work.
5. **Actions** tab > **Update FPL data** > **Run workflow**.
   When it's finished, the switches are in the app.
6. Open FPL Lab **from its home screen icon** (not in Safari), load your team if it
   asks, tap the gear, turn on **Deadline reminder** and tap **Allow**. A first
   notification should arrive within a few seconds. Then try **Send me a test**.

When it works, add a line about it to `WHATS_NEW` in `site/index.html`.

**If the switches show but say the service isn't answering**, step 3 didn't
finish: open the run on the Actions tab and read the last red line.

## Turning it off

Delete the variable `FPL_PUSH_URL`, then run the data run. The switches go, and
`news.json` with them, and the Worker sends nothing while that file is missing. To stop everything at
once and delete every sign-up: Cloudflare > **Workers & Pages** > `fpl-lab-push` >
**Settings** > **Delete**. That can't be undone: everyone would have to sign up again.

## How it works

    engine -> site/news.json (deadlines, FPL's flags, last finished gameweek)
                   |  read every 5 minutes
             push Worker -> Apple / Google / Mozilla / Microsoft -> the phone -> site/sw.js

- `src/index.js`: the requests from the app, the database, who hears what, sending.
- `src/rules.js`: allowed push services, checks on what comes in, quiet hours, wording.
- `src/webpush.js`: encryption (RFC 8291) and the signed header (VAPID, RFC 8292),
  with nothing but the platform's own cryptography.
- `site/sw.js`: shows the message. For the deadline reminder it adds the captain and
  the flagged players **on the phone**, from a note the app left there, so the
  service is never told who anyone's captain is.

**What is stored** for each device: its push address and the two keys its browser
made, the three choices, when it was last seen, and the kind and time of the last
eight days' messages. The numbers of up to 15 players are stored **only while player
news is on**. No names, no FPL IDs, no IP addresses. Turning everything off deletes
the device. So does its push service saying it has gone (404 or 410), being
refused five times in a row, or 120 days without opening FPL Lab. "Forget my team"
turns player news off and deletes the numbers.

**Safety.** Only `https://fpllab.co.uk` may use it. Each visitor has 20 requests a
minute, a request may be 4 KB, 300 new devices may join in an hour and 5,000 in
all (refused sign-ups are counted apart, so junk can't lock people out). It only ever sends to the four browser makers' push services and doesn't
follow redirects. A new device is saved only after its push service has accepted a
first message. Changing a device needs the secret its browser made.

**Why a Durable Object and not KV.** KV's free plan allows 1,000 writes a day and
can show old values for a minute, so two runs could send the same message. The
Durable Object is one small SQLite database, does one thing at a time, and is on
the free plan. The private key is made there and never leaves it. If the Worker is
deleted, the key goes too; phones sign up again by themselves within a week of
FPL Lab being used.

## How many people it carries

20 messages go out at a time (about 0.3 ms of processor time each, measured in
Cloudflare's own runtime on a computer), one lot a second or two after the
other. So 1,000 reminders take about 2 minutes and 5,000 about 10. The daily limits
on the free plan are 100,000 requests and 100,000 rows written; a message needs
roughly three rows and a twentieth of a request, so a day when everyone gets two
messages uses about a third of the rows at 5,000 devices. That's why
`MAX_DEVICES` is 5,000. These are sums, not a live test. Beyond that, Cloudflare's
paid plan ($5 a month) and a higher `MAX_DEVICES` would do.

It uses one of the free plan's five scheduled Workers (the timer uses another).

## Limits worth knowing

- **iPhone and iPad** need iOS 16.4 or later and FPL Lab added to the home screen.
  The home screen app keeps its own settings, so the team is loaded again there.
- The phone only knows the team as it was when FPL Lab was last opened. If that
  was before the current gameweek, the reminder leaves the captain out.
- News is as quick as the data runs: three a day, and hourly in the last 12 hours
  before a deadline.
- Quiet hours are UK time for everyone.
- If a push service doesn't answer, the message isn't tried again: it may have
  arrived, and a second one would be worse than none.

## Tests

    node tests/push.test.mjs                                  # the service: a few seconds, no internet
    NODE_PATH=$(npm root -g) node tests/push.app.test.js      # the app, sw.js and the service together: about 30 seconds

The second uses real encryption and the real `sw.js` in Chromium, with a pretend
push service. **Not tested:** a real push service, a real iPhone or Android phone,
and Cloudflare itself.
