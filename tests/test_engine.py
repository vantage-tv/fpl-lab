"""Quick checks of the engine's rules on small made-up inputs. Run: python tests/test_engine.py"""
import contextlib
import datetime as dt
import io
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import flag_watch as W  # noqa: E402
import football_data as F  # noqa: E402
import fpl_engine as E  # noqa: E402
import live as V  # noqa: E402
import news_watch as N  # noqa: E402
import rank_sample as R  # noqa: E402

NOW = pd.Timestamp("2026-12-23T12:00Z")


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        try:
            r = fn(*a, **k)
        finally:
            quiet.log = out.getvalue()
    return r


def league(n=6, last=4, squad=12):
    """A made-up league: n clubs, a double round-robin, the first `last` gameweeks played, `squad` players a club."""
    ids = list(range(1, n + 1))
    rounds, ring = [], ids[:]
    for _ in range(n - 1):
        rounds.append([(ring[i], ring[-1 - i]) for i in range(n // 2)])
        ring = [ring[0], ring[-1], *ring[1:-1]]
    rounds += [[(a, h) for h, a in r] for r in rounds]
    start = pd.Timestamp("2026-12-19T15:00Z") - pd.Timedelta(7 * (last - 1), unit="D")
    fx = pd.DataFrame([dict(id=f"m{g}-{h}", event=g, team_h=h, team_a=a, kickoff=start + pd.Timedelta(7 * (g - 1), unit="D"),
                            finished=g <= last, hs=2.0, **{"as": 1.0}, xg_h=1.6, xg_a=1.1)
                       for g, r in enumerate(rounds, 1) for h, a in r])
    hist = pd.DataFrame([dict(element=t * 100 + k, event=r.event, team=t, fixture=r.id, minutes=90 if k < 11 else 20, touches=40.0,
                              event_points=2 + (k % 3), starts=int(k < 11))
                         for r in fx[fx.finished].itertuples() for t in (r.team_h, r.team_a) for k in range(squad)])
    shots = pd.DataFrame([dict(fixture=r.id, event=r.event, team=r.team_h, opp=r.team_a) for r in fx[fx.finished].itertuples()])
    teams = pd.DataFrame(dict(id=ids, name=[f"Club {i}" for i in ids], short_name=[f"C{i}" for i in ids]))
    return NS(fixtures=fx, hist=hist, shots=shots, teams=teams, unscheduled=[], fixtures_live=True, fpl_next=last + 1, deadlines={})


class Downloads(unittest.TestCase):
    def read(self, *replies):
        with mock.patch.object(E, "_fetch_csv", side_effect=list(replies)) as f, mock.patch.object(E.time, "sleep"):
            try:
                return quiet(E._read, "http://x/y.csv", None), f.call_count
            except E.DataUnavailable as e:
                return e, f.call_count

    def test_only_404_means_not_there(self):
        df = pd.DataFrame({"a": [1]})
        err = lambda c: urllib.error.HTTPError("u", c, "m", None, None)
        got, n = self.read(err(404))
        self.assertTrue(got.empty and n == 1)
        got, n = self.read(err(503), TimeoutError(), df)            # two bad tries, then it works
        self.assertEqual((len(got), n), (1, 3))
        for bad in (err(500), err(403), urllib.error.URLError("no route"), ConnectionResetError(), pd.errors.ParserError("cut off")):
            got, n = self.read(*[bad] * 4)
            self.assertIsInstance(got, E.DataUnavailable)
            self.assertEqual(n, 4)


class DataChecks(unittest.TestCase):
    def bad(self, ds, gws=None):
        return E.data_checks(ds, gws or [ds.fpl_next], NOW)[1]

    def test_clean(self):
        self.assertEqual(self.bad(league()), [])

    def test_missing_files(self):
        ds = league(); ds.hist = ds.hist[ds.hist.event != 3]
        self.assertIn("player stats missing for GW3", self.bad(ds)[0])
        ds = league(); ds.hist = ds.hist[~((ds.hist.event == 3) & (ds.hist.team == 2))]
        self.assertIn("GW3: C2", self.bad(ds)[0])
        ds = league(); ds.fixtures = ds.fixtures[ds.fixtures.event != 5]
        self.assertIn("27 of 30 matches loaded (GW5 has 0", self.bad(ds, [6])[0])
        ds = league(); ds.shots = ds.shots[ds.shots.event != 2]
        self.assertIn("no shots for 3 matches", self.bad(ds)[0])

    def test_wrong_gameweek(self):
        ds = league()
        self.assertIn("FPL says GW5", self.bad(ds, [6])[0])

    def test_postponed_and_double_pass(self):
        ds = league()
        i = ds.fixtures.index[ds.fixtures.event == 5][0]
        row = ds.fixtures.loc[i]
        ds.unscheduled = [dict(h=int(row.team_h), a=int(row.team_a))]
        ds.fixtures = ds.fixtures.drop(i)
        self.assertEqual(self.bad(ds), [])
        ds = league()
        ds.fixtures.loc[i, "event"] = 6
        self.assertEqual(self.bad(ds), [])

    def test_match_just_finished_gets_time(self):
        ds = league()
        ds.hist = ds.hist[ds.hist.fixture != "m4-1"]
        ds.fixtures.loc[ds.fixtures.id == "m4-1", "kickoff"] = NOW - pd.Timedelta(5, unit="h")
        self.assertEqual(self.bad(ds), [])

    def test_later_matches_can_still_be_filling_in(self):
        ds = league()      # one match of the gameweek two days ago, the others just over and without their match detail yet
        late = (ds.fixtures.event == 4) & (ds.fixtures.id != "m4-1")
        ds.fixtures.loc[ds.fixtures.id == "m4-1", "kickoff"] = NOW - pd.Timedelta(40, unit="h")
        ds.fixtures.loc[late, "kickoff"] = NOW - pd.Timedelta(5, unit="h")
        ds.hist.loc[ds.hist.fixture.isin(set(ds.fixtures[late].id)), "touches"] = float("nan")
        self.assertEqual(self.bad(ds), [])
        ds.hist.loc[ds.hist.event == 4, "touches"] = float("nan")
        self.assertIn("no player match stats for GW4", self.bad(ds)[0])

    def test_failed_checks_reach_the_safety_net(self):
        data = dict(meta=dict(gws=[5], data_check=(["fine"], ["gone"]), shift=0.4), players=[], fixtures=[])
        ok, bad = E.sanity_checks(data)
        self.assertIn("gone", bad)
        self.assertTrue(any("more than usual" in x for x in ok))

    def test_shift_is_measured_not_blocking(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "last_run.json").write_text(json.dumps(dict(gw=5, players={str(i): [3.0, 9] for i in range(60)})))
            data = dict(meta=dict(gws=[5]), players=[dict(id=i, ep=[3.5]) for i in range(60)])
            self.assertEqual(quiet(E.projection_shift, d, data), 0.5)
            self.assertIn("WARNING", quiet.log)
            data["meta"]["gws"] = [6]
            self.assertIsNone(quiet(E.projection_shift, d, data))

    def test_deadline_moves_the_gameweek_on(self):
        fx = league().fixtures
        gw5 = fx[fx.event == 5].kickoff.min()
        self.assertEqual(E.next_gameweeks(fx, gw5 - pd.Timedelta(3, unit="h"))[0], 5)
        self.assertEqual(E.next_gameweeks(fx, gw5 - pd.Timedelta(1, unit="h"))[0], 6)
        early = {5: gw5 - pd.Timedelta(20, unit="h")}                   # FPL kept Friday's deadline after the first match moved
        self.assertEqual(E.next_gameweeks(fx, gw5 - pd.Timedelta(3, unit="h"), early)[0], 6)


class Availability(unittest.TestCase):
    dates = {17: dt.datetime(2026, 12, 26, 12, 30), 18: dt.datetime(2026, 12, 30, 19, 30), 19: dt.datetime(2027, 1, 2, 12, 30), 20: dt.datetime(2027, 1, 9, 15)}
    gws = [17, 18, 19, 20]

    def av(self, news, status="s", club=None, chance=0):
        return E.availability(dict(status=status, news=news, chance_of_playing_next_round=chance), self.dates, self.gws, club)

    def test_suspended_until_the_date(self):
        self.assertEqual(self.av("Suspended until 2 Jan"), [0, 0, 1, 1])                    # may play on the day itself
        self.assertEqual(self.av("Suspended until 30 Dec"), [0, 1, 1, 1])
        self.assertEqual(self.av("Suspended"), [0, 1, 1, 1])                                # no date: as before

    def test_his_own_club_decides(self):
        d = dt.date
        club = {17: [d(2026, 12, 26)], 18: [d(2026, 12, 31)], 19: [d(2027, 1, 3)], 20: [d(2027, 1, 9)]}
        self.assertEqual(self.av("Suspended until 31 Dec", club=club), [0, 1, 1, 1])        # the gameweek starts on the 30th, his club plays on the 31st
        self.assertEqual(self.av("Suspended until 3 Jan", club=club), [0, 0, 1, 1])
        club[18] = [d(2026, 12, 29), d(2027, 1, 1)]
        self.assertEqual(self.av("Suspended until 31 Dec", club=club), [0, 0.5, 1, 1])      # a double: back for one of the two

    def test_new_year(self):
        jan = {20: dt.datetime(2027, 1, 2), 21: dt.datetime(2027, 1, 9)}
        p = dict(status="s", news="Suspended until 28 Dec", chance_of_playing_next_round=0)
        self.assertEqual(E.availability(p, jan, [20, 21]), [0, 1])                           # an old date doesn't become next December
        self.assertEqual(self.av("Knee injury - Expected back 2 Jan", "i"), [0, 0, 0.85, 0.85])

    def test_how_soon_they_come_back(self):
        B, R = {k: E.RETURN_SHARE[k] for k in E.RETURN_SHARE}, E.RETURN_SHARE
        go = lambda news, st="i", ch=0, club=None: E.availability(dict(status=st, news=news, chance_of_playing_next_round=ch), self.dates, self.gws, club, E.FLAG_CHANCE, B)
        self.assertEqual(go("Hamstring injury - Unknown return date"), [0, *R["unknown"][:3]])
        d = dict(R["date"])
        self.assertEqual(go("Knee injury - Expected back 2 Jan"), [0, d[-14], d[0], d[4]])              # 3 days before, on the day, 7 days after
        self.assertEqual(go("Knee injury - Expected back 20 Dec"), [R["due"], d[4], d[4], d[8]])        # still listed after the date: counted from the coming match
        self.assertEqual(go("Knee injury - Expected back 1 May"), [0, 0, 0, 0])
        c = dt.date; self.assertEqual(go("Knee injury - Expected back 2 Jan", club={19: [c(2027, 1, 6)]})[2], d[4])   # his own club's match day
        on = lambda day: E.availability(dict(status="i", news="Expected back 20 Dec", chance_of_playing_next_round=0), self.dates, self.gws, None, E.FLAG_CHANCE, B, day)
        self.assertEqual(on(c(2026, 12, 18)), [d[4], d[8], d[8], d[15]])                               # before his date: counted from it
        self.assertEqual(on(c(2026, 12, 20)), on(None)); self.assertEqual(on(c(2030, 1, 1)), on(None))  # from the day itself, and in re-runs of old weeks
        two = E.availability(dict(status="i", news="Expected back 4 Jan", chance_of_playing_next_round=0), self.dates, self.gws, {19: [c(2027, 1, 2), c(2027, 1, 6)]}, E.FLAG_CHANCE, B)
        self.assertAlmostEqual(two[2], (d[-14] + d[0]) / 2)                                            # a double: each match by itself
        for a in (75, 50, 25): self.assertEqual(go(f"Knock - {a}% chance of playing", "d", a), [E.FLAG_CHANCE[a], *R[a][:3]])
        self.assertEqual(go("", "a"), [1] * 4); self.assertEqual(go("Suspended until 2 Jan", "s"), [0, 0, 1, 1])
        far = E.availability(dict(status="i", news="Unknown return date", chance_of_playing_next_round=0), {}, list(range(20)), None, E.FLAG_CHANCE, B)
        self.assertEqual(far[-1], 1.0)                                                                  # the last share holds from then on

    def test_a_better_flag_is_never_worse(self):
        for R in (E.RETURN_SHARE, E.RETURN_SHARE_NOT_LAST):
            at = lambda k, i: R[k][min(i, len(R[k]) - 1)]
            for i in range(10): self.assertTrue(at(75, i) >= at(50, i) >= at(25, i) >= at("unknown", i))
            for k in ("unknown", 75, 50, 25): self.assertEqual(R[k], sorted(R[k])); self.assertEqual(R[k][-1], 1)
            v = [x for _, x in R["date"]]; self.assertEqual(v, sorted(v))

    def test_two_matches_in_one_gameweek_are_not_a_rest(self):
        ko = pd.to_datetime(["2027-01-02T15:00Z", "2027-01-05T20:00Z"])
        for ev, want in ((20, set()), (21, {1})):
            h = pd.DataFrame(dict(element=1, event=[20, ev], fixture=["a", "b"], minutes=[90, 10], starts=[1, 0]))
            self.assertEqual(E.rested_last(NS(hist=h, fixtures=pd.DataFrame(dict(id=["a", "b"], kickoff=ko)))), want)

    def test_others_unchanged(self):
        self.assertEqual(self.av("", "a", chance=0), [1] * 4)
        self.assertEqual(self.av("Knock - 75% chance of playing", "d", chance=75), [0.75, 1, 1, 1])
        self.assertEqual(self.av("Has joined another club", "u"), [0] * 4)

    def test_not_available_this_week(self):
        self.assertEqual(self.av("Ineligible to face parent club - Expected back 27 Dec", "n"), [0, 1, 1, 1])
        self.assertEqual(self.av("International duty - Expected back 2 Jan", "n"), [0, 0, 0.85, 0.85])
        self.assertEqual(self.av("International duty", "n"), [0] * 4)


class MatchClubs(unittest.TestCase):
    """Clubs 1 to 4. Player 9 is at club 2 now."""
    fx = pd.DataFrame([dict(id=f"m{i}", event=i, team_h=h, team_a=a, kickoff=pd.Timestamp("2026-08-15T15:00Z") + pd.Timedelta(7 * i, unit="D"), hs=2.0, **{"as": 1.0})
                       for i, (h, a) in enumerate([(1, 3), (4, 1), (1, 2), (2, 3), (4, 2)], 1)])
    players = pd.DataFrame([dict(id=9, team=2, element_type=3), dict(id=8, team=3, element_type=2)])

    def clubs(self, games, shots=(), was=None, conceded=None):
        pm = pd.DataFrame([dict(match_id=f"m{g}", player_id=9, minutes_played=90, team_goals_conceded=(conceded or {}).get(g)) for g in games]
                          + [dict(match_id="m1", player_id=8, minutes_played=90, team_goals_conceded=2)])
        sh = pd.DataFrame([dict(match_id=f"m{g}", player_id=9, is_home=h) for g, h in shots], columns=["match_id", "player_id", "is_home"])
        return E.match_clubs(pm, sh, self.players, self.fx, was)

    def test_moved_after_two_matches(self):
        self.assertEqual(self.clubs([1, 2, 4, 5]), {(9, 1): 1, (9, 2): 1})

    def test_old_club_against_new_club(self):
        self.assertEqual(self.clubs([1, 2, 3, 4], shots=[(3, True)]), {(9, 1): 1, (9, 2): 1, (9, 3): 1})     # his shot was for the home side
        self.assertEqual(self.clubs([1, 2, 3, 4], shots=[(3, False)]), {(9, 1): 1, (9, 2): 1})
        self.assertEqual(self.clubs([1, 2, 3, 4], conceded={3: 1}), {(9, 1): 1, (9, 2): 1, (9, 3): 1})       # home won 2-1 and his side let in one

    def test_one_match_before_the_move(self):
        self.assertEqual(self.clubs([1, 4]), {})                                                             # nothing to go on: left alone
        self.assertEqual(self.clubs([1, 4], was={9: 3}), {(9, 1): 3})

    def test_nobody_moved(self):
        self.assertEqual(self.clubs([3, 4, 5]), {})

    def test_history_uses_the_old_club(self):
        pg = pd.DataFrame([dict(id=9, gw=1, minutes=90, starts=1, event_points=6, goals_scored=1, assists=0, saves=0, bonus=0, yellow_cards=0,
                                defensive_contribution=5, expected_goals=0.4, expected_assists=0.1, clean_sheets=0)])
        pm = pd.DataFrame([dict(match_id="m1", player_id=9, xg=0.5, xa=0.1)])
        h = E.build_history(pg, pm, self.players, self.fx.assign(finished=True), {(9, 1): 1})
        self.assertEqual((h.team[0], h.opp[0], h.fixture[0], h.xg[0]), (1, 3, "m1", 0.5))


class GoalsLines(unittest.TestCase):
    """Three expected goals: 0-2 goals 42.32%, exactly 3 22.40%, 4+ 35.28%."""

    def test_known_values(self):
        self.assertAlmostEqual(E.over_chance(3, 2.5), 0.57681, 4)
        self.assertAlmostEqual(E.over_chance(3, 3), 0.35277 / (1 - 0.22404), 4)                      # 3 exactly: stake back
        self.assertAlmostEqual(E.over_chance(3, 2.75), (0.35277 + 0.11202) / (1 - 0.11202), 4)       # half on 2.5, half on 3
        self.assertAlmostEqual(E.over_chance(3, 3.25), 0.35277 / (1 - 0.11202), 4)                   # half on 3, half on 3.5

    def test_every_line_gives_the_same_total(self):
        for mu in (1.8, 2.7, 3.6, 4.4):
            for line in (1.5, 2, 2.25, 2.5, 2.75, 3, 3.25, 3.5, 4):
                self.assertAlmostEqual(E.goals_from_line(E.over_chance(mu, line), line), mu, 6)

    @staticmethod
    def event(*totals, h2h=(1.9, 4.2, 3.9), home="Club 1", away="Club 2"):
        """totals: one bookmaker each, a list of (line, over price, under price)."""
        bks = [dict(markets=[dict(key="h2h", outcomes=[dict(name=home, price=h2h[0]), dict(name="Draw", price=h2h[1]), dict(name=away, price=h2h[2])])]
                    + ([dict(key="totals", outcomes=[o for line, over, under in t for o in (dict(name="Over", price=over, point=line), dict(name="Under", price=under, point=line))])] if t else []))
               for t in totals]
        return dict(home_team=home, away_team=away, bookmakers=bks, commence_time="2026-12-26T15:00Z")

    look = {"club 1": 1, "club 2": 2}

    def fair(self, mu, line):
        p = E.over_chance(mu, line)
        return (line, 0.95 / p, 0.95 / (1 - p))                                                      # with the bookmaker's cut

    def test_any_line_is_used(self):
        for lines in ([[self.fair(3.4, 2.5)]], [[self.fair(3.4, 3)]], [[self.fair(3.4, 3.25)]], [[self.fair(3.4, 3.5)], [self.fair(3.4, 3), self.fair(3.4, 2.5)]]):
            b = quiet(E.odds_from_odds_api, [self.event(*lines)], self.look)[(1, 2)]
            self.assertAlmostEqual(b["lh"] + b["la"], 3.4, 2)
            self.assertAlmostEqual(b["po"], E.over_chance(3.4, 2.5), 2)
            self.assertGreater(b["lh"], b["la"])
        self.assertIn("goals lines 2.5 (1), 3 (1), 3.5 (1)", quiet.log)

    def test_the_old_line_gives_the_old_answer(self):
        b = quiet(E.odds_from_odds_api, [self.event([(2.5, 1.7, 2.2)])], self.look)[(1, 2)]
        ph, _, pa = E._devig(1.9, 4.2, 3.9)
        self.assertAlmostEqual(b["po"], E._devig(1.7, 2.2)[0], 3)
        lh, la = E.implied_goals(ph, pa, E._devig(1.7, 2.2)[0])
        self.assertAlmostEqual(b["lh"], lh, 3)
        self.assertAlmostEqual(b["la"], la, 3)

    def test_no_total_uses_our_own(self):
        book = quiet(E.odds_from_odds_api, [self.event([])], self.look)
        self.assertIsNone(book[(1, 2)]["lh"])
        tm = dict(mu_h=1.6, mu_a=1.4, att={1: 1.0, 2: 1.0}, dfn={1: 1.0, 2: 1.0})
        E.fill_totals(book, tm)
        b = book[(1, 2)]
        self.assertAlmostEqual(b["lh"] + b["la"], 3.0, 2)
        self.assertIn("total from our model", b["src"])
        E.fill_totals(None, tm)

    def test_nonsense_is_ignored(self):
        ev = self.event([(2.5, 1.8, 2.1)])
        ev["bookmakers"][0]["markets"][1]["outcomes"] += [dict(name="Over", price=1.5, point=None), dict(name="Over", price=1.5, point=2.6), dict(name="Under", price=2)]
        self.assertEqual(quiet(E.odds_from_odds_api, [ev], self.look)[(1, 2)]["po"], round(E._devig(1.8, 2.1)[0], 3))
        self.assertEqual(quiet(E.odds_from_odds_api, [dict(home_team="Nobody", away_team="Club 2", bookmakers=[])], self.look), {})


class Scores(unittest.TestCase):
    def df(self):
        return pd.DataFrame([   # id, n, pos, ours, fpl, avg, pts, mins
            (1, "A", 3, 5.0, 6.0, 4.0, 10.0, 90), (2, "B", 3, 5.0, 6.0, 3.0, 2.0, 90), (3, "C", 2, 3.0, 2.0, 5.0, 1.0, 90),
            (4, "D", 2, 2.0, 4.0, 2.0, 0.0, 0), (5, "E", 4, 1.0, 1.0, 1.0, 3.0, 20), (6, "F", 4, 0.2, 0.1, 0.5, 9.0, 90),
            (7, "G", 3, 1.5, None, 0.5, 2.0, 90)], columns="id n pos ours fpl avg pts mins".split())

    def test_extra_scores_by_hand(self):
        x = E.extra_scores(self.df())                                   # F is under 1 for both, G has no FPL figure: both left out
        self.assertAlmostEqual(x["rmse"], math.sqrt((25 + 9 + 4 + 4 + 4) / 5), 3)
        self.assertAlmostEqual(x["rmse_fpl"], math.sqrt((16 + 16 + 1 + 16 + 4) / 5), 3)
        self.assertAlmostEqual(x["mae_avg"], (6 + 1 + 4 + 2 + 2) / 5, 3)
        self.assertEqual(x["cap_pts"], 6)                               # A and B tied at the top: 10 and 2
        self.assertEqual(x["cap_fpl_pts"], 6)
        self.assertEqual(x["cap_avg_pts"], 1)
        self.assertAlmostEqual(x["rank"], self.df().iloc[:5].ours.corr(self.df().iloc[:5].pts, method="spearman"), 3)

    def test_week_and_summary(self):
        w, _ = E.score_week(self.df(), 9)
        self.assertEqual((w["cap"]["pts"], w["cap"]["tied"], w["cap_fpl"]["pts"]), (6, 2, 6))
        s = E.summarise([w, dict(w, gw=10, rmse=w["rmse"] * 2)])
        self.assertAlmostEqual(s["rmse"], w["rmse"] * math.sqrt(2.5), 2)
        self.assertEqual((s["cap"], s["cap_avg"], s["mae_avg"]), (6, 1, 3))

    def test_simple_average(self):
        ds = league(n=4, last=3)
        ds.players = pd.DataFrame([dict(id=101, team=1, status="a"), dict(id=102, team=1, status="d", chance_of_playing_next_round=50, news=""), dict(id=999, team=2, status="a")])
        a = E.simple_average(ds)
        self.assertAlmostEqual(a[101], (3 * 3 + 3) / 6)                 # 3 points in each of 3 games, then three games of 1
        self.assertAlmostEqual(a[102], (3 * 4 + 3) / 6 * 0.5)
        self.assertAlmostEqual(a[999], 0.5)

    def test_tuning_keeps_the_seasons_apart(self):
        rng = np.random.default_rng(1)
        rows = []
        for season in ("a", "b"):
            for gw in range(1, 7):
                for pid in range(40):
                    ours = round(rng.uniform(1, 6), 2)
                    rows.append((season, gw, ours, round(rng.uniform(1, 6), 1), round(max(0, ours + rng.normal(0, 2))), 0.1, 3, pid))
        t = E.lab_tuning(rows)
        self.assertEqual((t["gws"], t["w_fpl"], t["kappa"]), (12, 0.0, 0))
        better = [(s, g, o, p, p, x, pos, i) for s, g, o, _, p, x, pos, i in rows]       # FPL exactly right: it earns its weight
        self.assertGreaterEqual(E.lab_tuning(better)["w_fpl"], 0.4)
        hair = [(s, g, o, round(o + (p - o) * 0.005, 4), p, x, pos, i) for s, g, o, _, p, x, pos, i in rows]
        t = E.lab_tuning(hair)                                                            # better by a hair: tested, not used
        self.assertGreater(t["w_tested"], 0)
        self.assertEqual(t["w_fpl"], 0.0)


class BookWeight(unittest.TestCase):
    @staticmethod
    def rows(n, truth, seed):
        """Matches where our figure and the market's are both off, and the real mean is `truth` of the way to the market."""
        rng = np.random.default_rng(seed)
        m, b = rng.uniform(0.6, 2.6, n), rng.uniform(0.6, 2.6, n)
        return [(float(x), float(y), int(rng.poisson(truth * y + (1 - truth) * x))) for x, y in zip(m, b)]

    def test_needs_both_seasons_to_agree(self):
        good, poor = self.rows(600, 0.9, 1), self.rows(600, 0.1, 2)
        self.assertIsNone(E.fit_book_weight(good[:20]))
        self.assertGreater(quiet(E.fit_book_weight, good)["w"], 0.7)
        self.assertGreater(quiet(E.fit_book_weight, good, self.rows(600, 0.9, 3))["w"], 0.7)      # both say trust the market more
        f = quiet(E.fit_book_weight, good, poor[:200])                                            # they disagree
        self.assertEqual((f["w"], f["this"], f["last"]), (E.BOOK_START, 300, 100))
        self.assertIn("300 this season, 100 last season", quiet.log)
        self.assertEqual(quiet(E.fit_book_weight, [], good)["w"], E.BOOK_START)                   # last season alone can't move it
        self.assertEqual(quiet(E.fit_book_weight, good[:20], good)["w"], E.BOOK_START)

    def test_last_seasons_odds_are_added_and_nothing_else_changes(self):
        prev = league(last=10)
        odds = dict(lh=1.62, la=1.11)
        prev.results_odds = {i: odds for i in prev.fixtures.id}
        ratings = dict(mu_h=1.5, mu_a=1.2, att={t: 1.0 for t in range(1, 7)}, dfn={t: 1.0 for t in range(1, 7)})
        with tempfile.TemporaryDirectory() as d, mock.patch.object(E, "at_cutoff", side_effect=lambda ds, k: k), mock.patch.object(E, "team_model", return_value=ratings) as tm:
            f = Path(d, "backtest.json")
            saved = dict(summary=dict(mae=1.966), weeks=[1, 2], stack_rows=[[4, 1.5]], odds_rows=[], model="x")
            f.write_text(json.dumps(saved))
            acc = json.loads(f.read_text())
            rows = quiet(E.fill_last_season_odds, prev, acc, f)
            self.assertEqual(len(rows), 7 * 3 * 2)                                                # GW4 to GW10, three matches, two sides
            self.assertEqual(rows[0][0], 1.5)
            self.assertEqual([c.args[0] for c in tm.call_args_list][:2], [3, 4])                  # ratings from before each gameweek
            self.assertEqual(json.loads(f.read_text()), dict(saved, odds_rows=rows))
            prev.results_odds = {}                                                                # the site is down next time
            self.assertEqual(quiet(E.fill_last_season_odds, prev, json.loads(f.read_text()), f), rows)
            self.assertEqual(json.loads(f.read_text())["odds_rows"], rows)
            self.assertEqual(quiet(E.fill_last_season_odds, prev, dict(odds_rows=[]), f), [])     # nothing to add: the file is left alone
            self.assertEqual(json.loads(f.read_text())["odds_rows"], rows)


class Wording(unittest.TestCase):
    def test_small_words(self):
        self.assertEqual([E.a_an(x) for x in ("8%", "11%", "18%", "80%", "75%", "1%", "110%", "18.5")],
                         ["an 8%", "an 11%", "an 18%", "an 80%", "a 75%", "a 1%", "a 110%", "an 18.5"])
        self.assertEqual(E.blend_words(0.5), "gives each an equal say")
        self.assertEqual(E.blend_words(0.7), "counts the odds for 70% and the model for 30%")
        self.assertEqual(E.blend_words(0.3), "counts the odds for 30% and the model for 70%")

    def test_news_first(self):
        self.assertEqual(E.news_line("Virgil", "d", "Knee injury - 25% chance of playing", [17]),
                         ("Virgil is a doubt (knee injury, 25% chance of playing). This week’s projection allows for that.", False))
        self.assertEqual(E.news_line("Xhaka", "i", "Calf injury - Unknown return date", [17]), ("Xhaka is out (calf injury, no return date yet).", True))
        self.assertEqual(E.news_line("Gomes", "s", "Suspended until 2 Jan", [17, 18]), ("Gomes is suspended until 2 Jan and misses GW17 and GW18.", True))
        self.assertEqual(E.news_line("Drameh", "u", "Has joined Genoa permanently", [17]), ("Drameh has joined Genoa permanently, so he can’t be picked.", True))
        line, out_ = E.news_line("Garnacho", "n", "Ineligible to face parent club - Expected back 27 Dec", [17])
        self.assertTrue(out_ and line.startswith("Garnacho isn’t available this week (") and "can’t be picked" not in line, line)
        line, out_ = E.news_line("Giles", "i", "Calf injury - Expected back 26 Dec", [17], back=True, late=True)
        self.assertTrue(not out_ and "still lists him as injured" in line, line)
        line, out_ = E.news_line("Giles", "i", "Calf injury - Expected back 26 Dec", [17], back=True)
        self.assertTrue(not out_ and "due back in time" in line, line)
        self.assertEqual(E.news_line("Dovin", "u", "not included in squad.", [17])[0], "Dovin isn’t in his club’s squad, so he can’t be picked.")
        self.assertEqual(E.news_line("Ekitiké", "i", "Achilles injury - Unknown return date", [17])[0], "Ekitiké is out (Achilles injury, no return date yet).")

    def test_starts(self):
        s = dict(games=16, starts=16)
        self.assertEqual(E.starts_line(s, [True] * 5, 0.9), "He has started all 16 league games.")
        s = dict(games=16, starts=12)
        self.assertEqual(E.starts_line(s, [True] * 5, 0.32), "He has started all of the last 5 league games. Even so, we give him only a 32% chance of 60+ minutes this week.")
        self.assertEqual(E.starts_line(s, [False] + [True] * 4, 0.8), "He has started 4 of the last 5 league games.")
        self.assertEqual(E.starts_line(s, [False] * 4 + [True], 0.3), "He has started 1 of the last 5 league games: his minutes are the big risk.")
        self.assertEqual(E.starts_line(s, [False] * 5, 0.1), "He hasn’t started any of the last 5 league games: his minutes are the big risk.")
        self.assertEqual(E.starts_line(s, [False] * 3 + [True] * 2, 0.8), "He has started 2 of the last 5 league games, though we give him an 80% chance of 60+ minutes this week.")


class Summaries(unittest.TestCase):
    def test_one_main_threat_a_club_and_news_first(self):
        ds = league(n=4, last=3)
        ds.players = pd.DataFrame([dict(id=101, web_name="Star")])
        ds.hist = ds.hist[ds.hist.element.isin([101, 102, 103, 104])]
        tm = dict(ids=[1, 2, 3, 4], att={t: 1.0 for t in range(1, 5)}, dfn={t: 1.0 for t in range(1, 5)}, mu_h=1.5, mu_a=1.2, mrisk={})
        def player(pid, name, share, emins, status="a", news="", ep=4.0):
            r = dict(pos=4, share_g=share, share_a=0.1, emins=emins, p60=0.8, dc_hit=0, season=dict(mins=900, games=3, starts=3), profile={})
            return dict(p=dict(id=pid, web_name=name, team=1, status=status, news=news), r=r, ep=[ep, 1, 9], av=[0.0 if status == "s" else 1.0, 1, 1], next={})
        proj = {p["p"]["id"]: p for p in (player(101, "Star", 0.3, 80), player(102, "Fringe", 0.5, 10), player(103, "Banned", 0.4, 80, "s", "Suspended until 2 Jan", 0.0), player(104, "Second", 0.2, 70))}
        text = E.plain_summaries(ds, tm, {}, {}, [4, 5, 6], proj)[1]
        self.assertEqual([i for i, s in text.items() if "main goal threat" in s], [101])       # not the bit-part player with the bigger share, nor the banned one
        self.assertTrue(text[103].startswith("In plain terms: Banned is suspended until 2 Jan and misses GW4."))
        self.assertNotIn("bench or rotate", text[103])
        self.assertNotIn("started", text[103])
        self.assertIn("He has started all 3 league games.", text[101])
        self.assertIn("one of Club 1’s forwards, taking 20%", text[104])


class MinutesWhenHePlays(unittest.TestCase):
    """Model of 30 Dec 2026: his own minutes, players with none yet, and what FPL's flags are worth."""
    def test_his_own_minutes(self):
        o = E.OWN_MINUTES
        self.assertAlmostEqual(E.own_minutes(3, [], None), o["pos"][3])
        full, off = E.own_minutes(3, [90] * 15), E.own_minutes(3, [70] * 15 + [20, 0])           # games under an hour don't count
        self.assertTrue(87 < full < 90 and 70 < off < 74)
        self.assertGreater(E.own_minutes(3, [80], dict(n60=30, m60=90.0)), E.own_minutes(3, [80]))
        self.assertAlmostEqual(E.expected_minutes(dict(p60=0.9, p1=0.05, m60=88.0)), 0.9 * 88 + 0.05 * (o["sub"][0] + o["sub"][1] * 0.9))
        with mock.patch.object(E, "USE_OWN_MINUTES", False):
            self.assertAlmostEqual(E.expected_minutes(dict(p60=0.5, p1=0.3, m60=88.0)), 0.5 * E.MINS_IF_START + 0.3 * E.MINS_IF_SUB)

    def test_a_doubt_who_never_played_isnt_a_regular_coming_back(self):
        h = pd.DataFrame([dict(element=p, event=e, minutes=0, starts=0) for p in (1, 2) for e in range(1, 13)])
        ds = NS(hist=h, snaps=pd.DataFrame([dict(id=p, gw=g, status="i") for p in (1, 2) for g in range(12)]), player_prior={2: dict(mins=2500)},
                players=pd.DataFrame(dict(id=[1, 2], status="d", element_type=4, team=1, now_cost=5.0)))
        m = E.minutes_model(ds, 12)
        self.assertLess(sum(m[1]), 0.05)                          # never played, wasn't a regular last season
        self.assertGreater(m[2][1], 5 * m[1][1])                  # a regular last season

    def test_flags(self):
        p = dict(status="d", news="Knock - 50% chance of playing", chance_of_playing_next_round=50)
        self.assertEqual(E.availability(p, {}, [1, 2]), [0.5, 0.75])                          # FPL's own figure: the simple average uses it
        a = E.availability(p, {}, [1, 2], flags=E.FLAG_CHANCE)
        self.assertEqual(a[0], E.FLAG_CHANCE[50]); self.assertAlmostEqual(a[1], a[0] + 0.25)
        self.assertEqual(E.availability(dict(p, status="a"), {}, [1], flags=E.FLAG_CHANCE), [1.0])
        self.assertEqual([E.fpl_chance(x) for x in (p, dict(p, status="a"), dict(p, status="i", chance_of_playing_next_round=0), dict(p, chance_of_playing_next_round=None))],
                         [0.5, None, None, None])                                             # what the app shows is FPL's own figure


class BackFromInjury(unittest.TestCase):
    """minutes_return: a game missed through injury isn't the same as being left out."""
    def run_(self, mins, flags, next_gw=None):
        ev = list(range(1, len(mins) + 1))
        return E.minutes_return(ev, mins, [int(m >= 60) for m in mins], lambda g: flags.get(g, "a"), next_gw or len(mins) + 1)

    def test_never_hurt(self):
        self.assertEqual(self.run_([90, 90, 0, 0, 90], {}), (0.0, 0.0, 0.0))          # two games on the bench, never flagged

    def test_games_since_he_came_back(self):
        back, reg, long_ = self.run_([90, 90, 0, 0, 90, 20], {3: "i", 4: "i"})
        self.assertAlmostEqual(back, 0.6 ** 2)
        self.assertAlmostEqual(reg, 0.6 ** 2 * 3 / 4)          # started 3 of the 4 games he was fit for
        self.assertAlmostEqual(long_, 0.6 ** 2 * 2 / 8)

    def test_hurt_after_the_deadline(self):
        self.assertEqual(self.run_([90, 0], {3: "d"})[0], 1.0)           # no flag before gameweek 2, flagged by the next deadline
        self.assertEqual(self.run_([90, 0], {})[0], 0.0)

    def test_fades_out(self):
        self.assertGreater(self.run_([0, 90, 90, 90, 90], {1: "i"})[0], 0)
        self.assertEqual(self.run_([0, 90, 90, 90, 90, 90], {1: "i"}), (0.0, 0.0, 0.0))

    def test_flag_but_he_played(self):
        self.assertEqual(self.run_([90, 90], {2: "d"}), (0.0, 0.0, 0.0))

    def test_settings_match_the_inputs(self):
        n, back, price = len(E.MINUTES_FEATURES), len(E.MINUTES_RETURN), len(E.MINUTES_PRICE)
        for c in (E.MINUTES_COEF, E.MINUTES_COEF_NOT_LAST):
            for k, m in dict(none=n, price=n + price, both=n + back + price, habit=n + back + price + len(E.MINUTES_HABIT),
                             rest=n + back + price + len(E.MINUTES_HABIT) + len(E.MINUTES_REST), **{"return": n + back}).items():
                self.assertEqual([len(r) for r in c[k]], [m, m])

    def test_each_switch_uses_its_own_settings(self):
        d = NS(hist=pd.DataFrame([dict(element=1, event=e, minutes=90, starts=1) for e in (1, 2)]), snaps=pd.DataFrame(columns=["gw", "id", "status", "now_cost"]),
               players=pd.DataFrame(dict(id=[1], team=1, status="a", element_type=3, now_cost=5.0)))
        p = {}
        for ret in (True, False):
            for price in (True, False):
                with mock.patch.object(E, "USE_MINUTES_RETURN", ret), mock.patch.object(E, "USE_MINUTES_PRICE", price):
                    x, (p1, p60) = E.minutes_design(d, 2)[1], E.minutes_model(d, 2)[1]
                    self.assertEqual(len(x), 15 + 3 * ret + 2 * price + 3 * (ret and price))
                    p[ret, price] = p60
        self.assertEqual(len(set(p.values())), 4)
        with mock.patch.object(E, "USE_MINUTES_EXTRAS", True), self.assertRaises(ValueError):
            E.minutes_model(d, 2)

    def test_returning_regular_gets_more_than_a_dropped_one(self):
        h = [dict(element=p, event=e, minutes=m, starts=int(m >= 60)) for p in (1, 2) for e, m in enumerate([90, 90, 90, 90, 0, 0, 25], 1)]
        snaps = pd.DataFrame([dict(id=p, gw=g, status="i" if p == 1 and g in (4, 5) else "a") for p in (1, 2) for g in range(8)])
        ds = NS(hist=pd.DataFrame(h), snaps=snaps, players=pd.DataFrame(dict(id=[1, 2], status="a", element_type=3, team=1, now_cost=5.0)))
        m = E.minutes_model(ds, 7)
        self.assertGreater(m[1][1], m[2][1] + 0.05)

    def test_rested_in_a_quick_turnaround(self):
        def ds(days, mins=10, pos=4, hurt=False):
            ko = [pd.Timestamp("2026-12-01T15:00Z") + pd.Timedelta(d, unit="D") for d in (0, 7, 14, 14 + days)]
            h = pd.DataFrame([dict(element=1, event=e, fixture=e, minutes=m, starts=int(m >= 60)) for e, m in enumerate([80, 85, 65, mins], 1)])
            snaps = pd.DataFrame([dict(id=1, gw=g, status="i" if hurt and g == 3 else "a") for g in range(5)])
            return NS(hist=h, snaps=snaps, fixtures=pd.DataFrame(dict(id=[1, 2, 3, 4], kickoff=ko)),
                      players=pd.DataFrame(dict(id=[1], status="a", element_type=pos, team=1, now_cost=7.8)))
        rested = lambda *a, **k: E.minutes_design(ds(*a, **k), 4)[1][-1]
        self.assertEqual([rested(3.3), rested(7), rested(3.3, 90), rested(3.3, 10, 1), rested(3.3, 0), rested(3.3, 0, 4, True)], [1, 0, 0, 0, 1, 0])
        self.assertGreater(E.minutes_model(ds(3.3), 4)[1][1], E.minutes_model(ds(7), 4)[1][1] + 0.05)

    def test_rest_wears_off(self):
        r = dict(p60=0.5, p1=0.4, m60=82.0, emins=50.0, rested=1.0)
        got = [E.rest_later(r, i)["p60"] for i in range(6)]
        self.assertEqual(got[0], 0.5); self.assertTrue(all(a > b for a, b in zip(got, got[1:])) and got[5] > 0.3)
        self.assertIs(E.rest_later(dict(r, rested=0.0), 3)["p60"], 0.5)


class Defcon(unittest.TestCase):
    """The chance of DEFCON points, worked out from action counts."""

    @staticmethod
    def games(counts, minutes=90, opp=2):
        n = len(counts)
        return pd.DataFrame(dict(opp=[opp] * n, defensive_contribution=[float(c) for c in counts], minutes=[minutes] * n)), np.arange(n, 0, -1)

    def rate(self, counts, pos=2, gen=1.0, prior=None, **k):
        g, age = self.games(counts, **k)
        return E.defcon_rate(pos, g, age, {2: gen}, prior)

    def test_chance_is_the_tail_of_a_negative_binomial(self):
        from scipy.stats import nbinom
        for pos, bar in E.DEFCON_THRESHOLD.items():
            for actions in (0.5, 4.0, 8.0, 12.0, 25.0):
                k, mu = E.DEFCON_FIT["spread"], actions * E.DEFCON_MINUTES[pos]
                self.assertAlmostEqual(E.defcon_chance(pos, actions), float(nbinom.sf(bar - 1, k, k / (k + mu))), places=9)
        self.assertEqual((E.defcon_chance(1, 9.0), E.defcon_chance(2, 0.0)), (0.0, 0.0))        # keepers never, nor a player who does nothing

    def test_near_misses_count(self):
        nines, zeros = self.rate([9] * 6), self.rate([2] * 6)        # neither has reached 10 yet
        self.assertGreater(E.defcon_chance(2, nines), 2.5 * E.defcon_chance(2, zeros))
        typical = E.DEFCON_FIT["rate"][2]
        self.assertAlmostEqual(self.rate([]), typical)
        self.assertTrue(typical < self.rate([12]) < self.rate([12] * 5) < self.rate([12] * 30) < 12)         # moves with the evidence
        self.assertGreater(self.rate([4, 4, 4, 12, 12, 12]), self.rate([12, 12, 12, 4, 4, 4]))               # recent games count more
        self.assertAlmostEqual(self.rate([12]), self.rate([6], minutes=45) + 0, delta=0.6)                    # per 90, not per match

    def test_last_season_and_opponents(self):
        keen = dict(dc_n=400.0, dc_90s=34.0)
        self.assertGreater(self.rate([], prior=keen), 10.5)
        self.assertGreater(self.rate([8] * 3, prior=keen), self.rate([8] * 3))
        self.assertLess(self.rate([10] * 5, gen=1.3), self.rate([10] * 5))        # ten against a team that makes everyone defend is worth less
        base = E.defcon_actions(9.0, 1.0, 1.35)
        self.assertAlmostEqual(base, 9.0)
        self.assertTrue(E.defcon_actions(9.0, 1.0, 1.35, home=True) < base < E.defcon_actions(9.0, 1.0, 1.35, home=False))
        self.assertTrue(base < E.defcon_actions(9.0, 1.2, 1.35) and base < E.defcon_actions(9.0, 1.0, 2.2))

    def test_switch(self):
        r = dict(E.default_rates(2), p60=0.9, emins=80.0, dc_hit=0.4, dc90=9.0, dc_rate=9.0)
        pts, det = E.fixture_points(r, 1.4, 1.35, 1.0, 1.0)
        self.assertAlmostEqual(pts["defcon"], 2 * 0.9 * E.defcon_chance(2, 9.0))
        self.assertAlmostEqual(det["dc_proj"], 9.0 * 80 / 90)
        with mock.patch.object(E, "USE_DEFCON_COUNTS", False):
            self.assertAlmostEqual(E.fixture_points(r, 1.4, 1.35, 1.0, 1.0)[0]["defcon"], 2 * 0.9 * 0.4)        # the old estimate


class YourTeam(unittest.TestCase):
    """Copies of what the app works out on the phone (teamFromApi, seasonAuditJs, decisionsVsLuckJs): keep them in step."""

    @staticmethod
    def ft(weeks, chips, nxt):
        hist = dict(current=[dict(event=e, event_transfers=n) for e, n, _ in weeks], chips=[dict(event=g, name=c) for c, g in chips])
        return E.team_from_api(1, nxt, dict(current_event=nxt - 1), hist, lambda gw: {})["ft"]

    def test_free_transfers_match_what_fpl_charged(self):
        seen = 0
        for h in json.loads((Path(__file__).parent / "fixtures" / "histories.json").read_text()):
            chips = {g: c for c, g in h["chips"]}
            for i, (gw, n, cost) in enumerate(h["weeks"]):
                if i == 0 or chips.get(gw) in ("wildcard", "freehit"):
                    continue
                have = self.ft(h["weeks"][:i], [c for c in h["chips"] if c[1] < gw], gw)
                self.assertEqual(cost, 4 * max(0, n - have), (gw, n, have))
                seen += n > have or n == have
        self.assertGreater(seen, 50)

    def test_chip_week_adds_nothing(self):
        w = [(1, 0, 0), (2, 0, 0), (3, 0, 0)]
        self.assertEqual(self.ft(w, [], 4), 3)
        self.assertEqual(self.ft(w, [("wildcard", 3)], 4), 2)
        self.assertEqual(self.ft(w, [("freehit", 3)], 4), 2)
        self.assertEqual(self.ft(w[1:], [], 4), 2)                          # joined in GW2

    def season(self):
        pts = {1: [2] * 6, 2: [5] * 6, 3: [1] * 6}                          # player: points in GW1 to GW6
        ds = NS(hist=pd.DataFrame([dict(element=p, event=g, event_points=v) for p, vs in pts.items() for g, v in enumerate(vs, 1)]),
                players=pd.DataFrame(dict(id=[1, 2, 3], web_name=["Old", "New", "Hit"])), fixtures=pd.DataFrame(dict(event=[6], finished=[True])))
        raw = dict(transfers=[dict(event=2, element_in=2, element_out=1), dict(event=4, element_in=3, element_out=2)],      # GW4 is the Free Hit
                   history=dict(current=[dict(event=g, points=50, total_points=50 * g) for g in range(1, 7)], chips=[dict(event=4, name="freehit")]),
                   picks={g: dict(picks=[dict(element=2, multiplier=2, is_captain=True)]) for g in range(1, 7)})
        return raw, ds

    def test_free_hit_does_not_end_a_signing(self):
        raw, ds = self.season()
        t = E.season_audit(raw, ds)["transfers"]
        self.assertEqual(len(t), 1)
        self.assertEqual((t[0]["weeks"], t[0]["net"]), (4, 12))             # GW2, 3, 5 and 6: 4 x (5 - 2)
        raw["history"]["chips"] = []                                        # without the chip it's a real sale after GW3
        self.assertEqual([(r["weeks"], r["net"]) for r in E.season_audit(raw, ds)["transfers"]], [(2, 6), (3, -12)])

    def test_luck_leaves_the_free_hit_out_too(self):
        raw, ds = self.season()
        rows = [[g, v, None, 0, 0, 3, p] for p, v in ((1, 2.0), (2, 4.0), (3, 1.0)) for g in range(1, 7)]
        t = E.decisions_vs_luck(raw, ds, rows)["transfers"]
        self.assertEqual([(x["weeks"], x["exp"], x["act"]) for x in t], [(4, 8.0, 12)])


class Status(unittest.TestCase):
    def data(self, **meta):
        fx = [dict(gw=17, ko="2026-12-26T12:30:00+00:00"), dict(gw=17, ko="2026-12-26T15:00:00+00:00"), dict(gw=17, ko="2026-12-26T15:00:00+00:00"),
              dict(gw=18, ko="2027-04-03T15:00:00+01:00"), dict(gw=18, ko=None), dict(gw=23, ko="2027-05-01T14:00:00+00:00")]
        return dict(fixtures=fx, meta={**dict(generated="2026-12-23T16:01+00:00", last_gw=16, gws=[17, 18], pending=[]), **meta})

    def test_dates(self):
        s = E.status_export(self.data(deadlines=[dict(gw=17, at="2026-12-26T11:00:00+00:00"), dict(gw=18, at="2027-04-03T12:15:00+00:00")],
                                      pending=[dict(h=1, a=2, gw=16, ko="2026-12-23T20:00:00+00:00"), dict(h=3, a=4, gw=16, ko=None)]))
        self.assertEqual(s, dict(generated="2026-12-23T16:01:00Z", last_gw=16, next_gw=17,
                                 deadlines=[dict(gw=17, at="2026-12-26T11:00:00Z"), dict(gw=18, at="2027-04-03T12:15:00Z")],      # FPL's own, not worked out
                                 kickoffs=["2026-12-23T20:00:00Z", "2026-12-26T12:30:00Z", "2026-12-26T15:00:00Z", "2027-04-03T14:00:00Z"]))

    def test_older_data_file(self):
        self.assertEqual(E.status_export(self.data())["deadlines"], [dict(gw=17, at="2026-12-26T11:00:00Z"), dict(gw=18, at="2027-04-03T12:30:00Z")])


class PushNews(unittest.TestCase):
    """news.json, read by the notification service (push/)."""
    def data(self, players=(), **meta):
        base = Status().data(deadlines=[dict(gw=17, at="2026-12-26T11:00:00+00:00")], push="https://push.fpllab.co.uk",
                             source="FPL Core Insights, with live prices and news from the official FPL API", **meta)
        return dict(base, players=list(players))

    P = [dict(id=1, n="Fit", st="a", av=[1.0], news="", own=9.0), dict(id=2, n="Doubt", st="d", av=[0.75, 1.0], news="Knee injury - 75% chance of playing", own=9.0),
         dict(id=3, n="Out", st="i", av=[0.0], news="Thigh injury - Unknown return date", own=0.0), dict(id=4, n="Gone", st="u", av=[0.0], news="Has joined Al Hilal permanently", own=0.0),
         dict(id=5, n="Sold", st="u", av=[0.0], news="Has joined Al Hilal permanently", own=1.2)]

    def test_flags(self):
        n = E.news_export(self.data(self.P))
        self.assertEqual(n["out"], {2: ["Doubt", 75, "knee injury, 75% chance of playing"], 3: ["Out", 0, "thigh injury, no return date yet"], 5: ["Sold", 0, "has joined Al Hilal permanently"]})
        self.assertEqual((n["done_gw"], n["next_gw"], n["season"], n["deadlines"]), (16, 17, E.SEASON, [dict(gw=17, at="2026-12-26T11:00:00Z"), dict(gw=18, at="2027-04-03T12:30:00Z")]))

    def test_no_flags_without_fpl(self):
        d = self.data(self.P); d["meta"]["source"] = "FPL Core Insights"
        self.assertIsNone(E.news_export(d)["out"])

    def test_the_gameweek_is_done_once_every_match_is_in(self):
        done = lambda **p: E.news_export(self.data(pending=[dict(h=1, a=2, **p)]))["done_gw"]
        self.assertEqual(done(gw=16, ko="2026-12-23T20:00:00+00:00"), 15)      # still to come
        self.assertEqual(done(gw=16, ko=None), 16)                             # postponed without a date
        self.assertEqual(done(gw=16, ko="2027-01-20T20:00:00+00:00"), 16)      # moved past the next deadline
        self.assertEqual(done(gw=3, ko="2026-12-23T20:00:00+00:00"), 16)       # an old one being played now

    def test_off_means_off(self):
        d = self.data(self.P); d["meta"]["push"] = None
        self.assertIsNone(E.news_export(d))
        for url, want in (("", None), ("https://push.fpllab.co.uk/", "https://push.fpllab.co.uk"), ("http://push.fpllab.co.uk", None), ("https://x/y?z", None)):
            with mock.patch.dict(os.environ, {"FPL_PUSH_URL": url}):
                self.assertEqual(E.push_address(), want)


class AverageTeam(unittest.TestCase):
    def test_owned_players_count_for_their_share(self):
        # a keeper half the teams own (no armband) and an outfielder everyone owns: he starts, and takes the whole armband
        p = [dict(pos=1, own=50.0, ep=[4.0]), dict(pos=4, own=100.0, ep=[6.0])]
        want = 0.5 * 4 / (1 + math.exp(-2.8)) + 6 / (1 + math.exp(-6.8)) + 6 + E.AVG_ADD
        self.assertAlmostEqual(E.average_team(p), round(want, 1))
        self.assertEqual(E.average_team([]), E.AVG_ADD)

    def test_only_weeks_forecast_beforehand_are_graded(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "gw17.json").write_text(json.dumps(dict(gw=17, avg=53.6))); Path(d, "gw16.json").write_text(json.dumps(dict(gw=16)))
            self.assertEqual(E.average_record(d, {16: 50, 17: 47, 18: 60}), [dict(gw=17, said=53.6, was=47)])
        self.assertEqual(E.average_record(None, {16: 50}), [])

    def test_transfer_counts_come_with_the_price(self):
        base = dict(transfers_in_event="1200", transfers_out_event=200)
        self.assertEqual({k: E.price_info(base)[k] for k in ("src", "net", "tin", "tout")}, dict(src="transfers", net=1000, tin=1200, tout=200))
        both = E.price_info({**base, "price_change_percent": 40.0})
        self.assertEqual((both["src"], both["pct"], both["tin"], both["tout"]), ("fpl", 40.0, 1200, 200))
        self.assertIsNone(E.price_info({}))
        self.assertNotIn("tin", E.price_info(dict(price_change_percent=1.0)))


T0 = dt.datetime(2027, 1, 8, 16, 30, tzinfo=dt.timezone.utc)          # a Friday, just after the weekend files appear
ago = lambda **k: F.stamp(T0 - dt.timedelta(**k))


class DownloadLimit(unittest.TestCase):
    """football-data.co.uk: two occasions in any seven days, whatever goes wrong."""
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.dir, self.n = Path(d.name), 0
        self.hub = self.dir / "hub.git"
        self.sh("init", "-q", "--bare", "-b", "main", str(self.hub))
        env = mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "GITHUB_REF_NAME": "main"}); env.start(); self.addCleanup(env.stop)
        self.first = self.clone()
        self.write(self.first, dict(claims=[]))

    def sh(self, *a, cwd=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout

    def clone(self):
        """A run's own checkout."""
        self.n += 1
        to = self.dir / f"run{self.n}"
        self.sh("clone", "-q", str(self.hub), str(to))
        return to

    def write(self, repo, log, store=None):
        """Put a log (None: no log at all) on the main branch."""
        self.sh("fetch", "-q", "origin", cwd=repo)
        if self.sh("ls-remote", str(self.hub), "main"):
            self.sh("reset", "-q", "--hard", "origin/main", cwd=repo)
        (repo / F.FOLDER).mkdir(parents=True, exist_ok=True)
        (repo / F.STORE).write_text(json.dumps(store or {}))
        if log is None:
            (repo / F.LOG).unlink(missing_ok=True)
        else:
            (repo / F.LOG).write_text(log if isinstance(log, str) else json.dumps(log))
        self.sh("add", "-A", cwd=repo); self.sh("commit", "-q", "--allow-empty", "-m", "x", cwd=repo); self.sh("push", "-q", "origin", "HEAD:main", cwd=repo)

    def log(self):
        return json.loads(self.sh("show", f"main:{F.LOG}", cwd=self.hub))

    def run_at(self, now, repo=None, get=None, deadline=dt.timedelta(hours=20)):
        """One data run. Returns how many files it asked the site for."""
        asked = []
        def fetch(url):
            asked.append(url)
            if get:
                return get(url)
            return pd.DataFrame([dict(Div="E0", Date="09/01/2027", HomeTeam="Arsenal", AwayTeam="Chelsea", FTHG=1, FTAG=0, Referee="M Oliver")])
        quiet(F.main, repo or self.clone(), now, fetch, lambda: [now + deadline])
        return len(asked)

    def test_the_rule(self):
        ok = lambda log, now=T0: F.allowed(log, now)[0]
        self.assertTrue(ok(dict(claims=[])))
        self.assertTrue(ok(dict(claims=[dict(at=ago(days=3)), dict(at=ago(days=8))])))
        self.assertFalse(ok(dict(claims=[dict(at=ago(days=3)), dict(at=ago(days=6, hours=23))])))
        self.assertFalse(ok(dict(claims=[dict(at=ago(hours=3))])))                      # one is left, but not on the same day
        self.assertFalse(ok(dict(claims=[dict(at=ago(days=-2)), dict(at=ago(days=3))])))   # a clock that was wrong
        self.assertFalse(ok(dict(claims=[], not_before=ago(days=-1))))
        for bad in (None, {}, [], "x", dict(claims=None), dict(claims=[{}]), dict(claims=[dict(at="soon")]), dict(claims=[dict(at="2027-01-01T00:00:00")])):
            self.assertFalse(ok(bad), bad)

    def test_the_shipped_log_is_readable_and_waits(self):
        log = json.loads((F.ROOT / F.LOG).read_text())
        self.assertTrue(F.allowed(dict(log, claims=[]), dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc))[0])
        self.assertFalse(F.allowed(log, dt.datetime(2026, 12, 25, 16, tzinfo=dt.timezone.utc))[0])

    def test_a_month_of_hourly_runs(self):
        """Every hour for five weeks, with a deadline always near: no rolling week ever holds more than two."""
        times = []
        for h in range(24 * 35):
            now = T0 + dt.timedelta(hours=h)
            log = dict(claims=[dict(at=F.stamp(t)) for t in times])
            if F.window(now) and F.allowed(log, now)[0]:
                times.append(now)
        self.assertGreaterEqual(len(times), 8)
        for t in times:
            self.assertLessEqual(sum(t <= u < t + dt.timedelta(days=7) for u in times), 2)

    def test_when_a_download_is_worth_it(self):
        at = lambda s: dt.datetime.fromisoformat(s + "+00:00")
        self.assertEqual([F.window(at(x)) for x in ("2027-01-08T15:59", "2027-01-08T16:00", "2027-01-09T10:00", "2027-01-05T15:00", "2027-01-07T15:00")],
                         [None, "weekend", "weekend", "midweek", None])
        tue = at("2027-01-05T15:30")
        self.assertTrue(F.worth_it("midweek", [at("2027-01-05T18:00")], tue))
        self.assertFalse(F.worth_it("midweek", [at("2027-01-09T11:00")], tue))              # Friday's download will do
        self.assertFalse(F.worth_it("weekend", [at("2027-01-16T11:00")], T0))               # no matches this weekend
        self.assertEqual(self.run_at(T0, deadline=dt.timedelta(days=8)), 0)
        self.assertEqual(self.log()["claims"], [])

    def test_runs_after_each_other(self):
        self.assertEqual(self.run_at(T0), 3)                                                # two files, and last season's once
        self.assertEqual(self.run_at(T0 + dt.timedelta(minutes=30)), 0)
        self.assertEqual(self.run_at(T0 + dt.timedelta(hours=3), self.first), 0)            # a checkout made before the first download
        self.assertEqual(len(self.log()["claims"]), 1)
        store = json.loads(self.sh("show", f"main:{F.STORE}", cwd=self.hub))                # saved even if the rest of the run fails
        self.assertEqual(store["seasons"][E.SEASON]["rows"][0]["ref"], "M Oliver")

    def test_counted_before_anything_is_downloaded_and_failures_count(self):
        def broken(url):
            self.assertEqual(len(self.log()["claims"]), 1)                                  # already on GitHub
            raise OSError("no route")
        self.write(self.first, dict(claims=[]), dict(coming=dict(fetched=ago(days=4), rows=[dict(h="a")])))
        self.assertEqual(self.run_at(T0, get=broken), 3)                                    # each file once, no retries
        self.assertEqual(self.run_at(T0 + dt.timedelta(hours=1)), 0)
        self.assertEqual(json.loads(self.sh("show", f"main:{F.STORE}", cwd=self.hub))["coming"]["rows"], [dict(h="a")])   # nothing lost

    def test_a_run_that_dies_has_still_been_counted(self):
        with mock.patch.object(F, "refresh", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_at(T0)
        self.assertEqual(self.run_at(T0 + dt.timedelta(hours=1)), 0)

    def test_no_log_no_download(self):
        for log in (None, "{cut off", dict(claims="x")):
            self.write(self.first, log)
            self.assertEqual(self.run_at(T0), 0)
        self.sh("remote", "set-url", "origin", str(self.dir / "gone"), cwd=self.first)       # GitHub can't be reached
        self.assertFalse(quiet(F.claim, self.first, T0, "weekend"))

    def test_two_runs_at_the_same_moment(self):
        """Both read the same log before either writes: only one gets the slot."""
        a, b, both, won = self.clone(), self.clone(), threading.Barrier(2, timeout=30), []
        real, seen = F.read_at, set()
        def together(root, commit, path):
            got = real(root, commit, path)
            if threading.get_ident() not in seen:
                seen.add(threading.get_ident()); both.wait()
            return got
        with mock.patch.object(F, "read_at", together), contextlib.redirect_stdout(io.StringIO()):
            runs = [threading.Thread(target=lambda r=r: won.append(F.claim(r, T0, "weekend"))) for r in (a, b)]
            [t.start() for t in runs]; [t.join() for t in runs]
        self.assertEqual(sorted(won), [False, True])
        self.assertEqual(len(self.log()["claims"]), 1)

    def test_a_push_in_between_only_means_another_look(self):
        real, other = F.push_file, self.clone()
        def busy(root, parent, path, *a):
            if not (other / "x").exists():
                (other / "x").write_text("1"); self.sh("add", "-A", cwd=other); self.sh("commit", "-qm", "x", cwd=other); self.sh("push", "-q", cwd=other)
            return real(root, parent, path, *a)
        with mock.patch.object(F, "push_file", busy):
            self.assertTrue(quiet(F.claim, self.clone(), T0, "weekend"))
        self.assertEqual(self.sh("show", "main:x", cwd=self.hub), "1")                      # the other push is still there

    def test_no_answer_to_the_claim_means_no_download(self):
        with mock.patch.object(F, "push_file", side_effect=subprocess.TimeoutExpired("git", 90)):
            self.assertEqual(self.run_at(T0), 0)

    def test_only_on_github_and_only_on_main(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
            self.assertEqual(self.run_at(T0), 0)
        with mock.patch.dict(os.environ, {"GITHUB_REF_NAME": "try-something"}):
            self.assertEqual(self.run_at(T0), 0)
        self.assertNotIn("_read(FD_", (F.ROOT / "engine" / "fpl_engine.py").read_text())
        for f in (F.ROOT / "engine").glob("*.py"):                                          # nothing else asks the site for a file
            if f.name != "football_data.py":
                self.assertNotIn("football-data.co.uk/fixtures", f.read_text(), f.name)

    def test_the_history_step_still_saves_after_a_download(self):
        """update.yml commits from its own checkout after football_data.py has pushed twice from the same one."""
        repo = self.clone()
        self.run_at(T0, repo)
        (repo / "history.json").write_text("{}")
        self.sh("add", "history.json", F.STORE, cwd=repo); self.sh("commit", "-qm", "history", cwd=repo)
        self.sh("pull", "-q", "--rebase", "--autostash", "origin", "main", cwd=repo); self.sh("push", "-q", "origin", "HEAD:main", cwd=repo)
        self.assertEqual(self.sh("show", "main:history.json", cwd=self.hub), "{}")
        self.assertEqual(len(self.log()["claims"]), 1)


class SavedFigures(unittest.TestCase):
    """What's kept from football-data.co.uk, and the engine working from it."""
    RAW = [dict(Div="E0", Date="22/12/2026", HomeTeam="Club 1", AwayTeam="Club 2", FTHG=2, FTAG=1, Referee="M Oliver", HY=2, AY=1, HR=0, AR=1, HF=10, AF=12,
                **{"AvgCH": 1.9, "AvgCD": 3.6, "AvgCA": 4.2, "AvgC>2.5": 1.8, "AvgC<2.5": 2.1, "B365H": 1.91}),
           dict(Div="E0", Date="23/12/2026", HomeTeam="Club 3", AwayTeam="Club 4", FTHG=None)]

    def test_no_prices_and_no_raw_files_are_kept(self):
        rows = E.fd_season_rows(pd.DataFrame(self.RAW))
        self.assertEqual(len(rows), 1)                                                      # the match not played yet is left out
        self.assertEqual(set(rows[0]), {"d", "h", "a", "ref", "yel", "red", "fouls", "lh", "la"})
        self.assertEqual((rows[0]["yel"], rows[0]["red"], rows[0]["fouls"]), (3, 1, 22))
        lam = E.closing_lambdas(self.RAW[0])
        self.assertAlmostEqual(rows[0]["lh"], lam[0], 3)
        coming = E.fd_coming_rows(pd.DataFrame([{**self.RAW[0], "AvgH": 1.9, "AvgD": 3.6, "AvgA": 4.2, "Avg>2.5": 1.8, "Avg<2.5": 2.1}]))
        self.assertEqual(set(coming[0]), {"d", "h", "a", "ref", "lh", "la", "ph", "pd", "pa", "po", "src"})
        shipped = json.loads((F.ROOT / F.STORE).read_text())
        kept = set(rows[0]) | set(coming[0])
        for r in shipped["coming"]["rows"] + [x for s in shipped["seasons"].values() for x in s["rows"]]:
            self.assertLessEqual(set(r), kept)

    def test_a_short_or_broken_file_never_replaces_a_fuller_one(self):
        ten = [dict(h=str(i)) for i in range(10)]
        store = dict(seasons={E.SEASON: dict(rows=ten), E.PREV_SEASON: dict(rows=[{}] * 380), "2020-2021": dict(rows=ten)}, referee_table=dict(at="x", rows=[]))
        asked = []
        def get(url):
            asked.append(url)
            return pd.DataFrame(self.RAW) if "mmz" in url else pd.DataFrame(dict(Div=["D1"], HomeTeam=["x"], AwayTeam=["y"]))
        new = quiet(F.refresh, dict(store, coming=dict(fetched="t", rows=ten)), T0, get)
        self.assertEqual(len(asked), 2)                                                     # last season is complete, so never asked for
        self.assertEqual((new["seasons"][E.SEASON]["rows"], new["coming"]["rows"]), (ten, ten))
        self.assertNotIn("2020-2021", new["seasons"])
        self.assertEqual(json.loads(F.dump(new)), new)                                      # the file on disk says the same

    def test_last_season_is_given_up_on_after_three_tries(self):
        store, n = {}, []
        def get(url):
            n.append(url); raise OSError
        for _ in range(5):
            store = quiet(F.refresh, store, T0, get)
        self.assertEqual(sum(E.season_code(E.PREV_SEASON) in u for u in n), 3)

    def test_coming_matches_only_while_they_count(self):
        ds, now = league(), pd.Timestamp("2027-01-08T18:00Z")
        ko = pd.Timestamp("2027-01-09T15:00Z")
        row = dict(d="09/01/2027", h="Club 1", a="Club 2", ref="M Oliver", lh=1.5, la=1.1, ph=.45, pd=.26, pa=.29, po=.5, src="football-data.co.uk (x)")
        store = dict(coming=dict(fetched="2027-01-08T16:30:00Z", rows=[row]))
        got = lambda kos={(1, 2): ko}, days=4, at=now, s=store: E.fd_coming(s, ds.teams, kos, days, at)
        self.assertEqual(list(got()), [(1, 2)])
        self.assertEqual(E.upcoming_referees(got()), {(1, 2): "M Oliver"})
        self.assertEqual(got(at=now + pd.Timedelta(5, unit="D"), kos={(1, 2): ko + pd.Timedelta(5, unit="D")}), {})   # too old
        self.assertEqual(got(kos={(1, 2): ko + pd.Timedelta(3, unit="D")}), {})             # moved since
        self.assertEqual(got(at=ko), {})                                                    # kicked off
        self.assertEqual(got(kos={(2, 1): ko}), {})
        for bad in ({}, dict(coming={}), dict(coming=dict(fetched="x", rows=[row])), None):
            self.assertEqual(got(s=bad), {})
        with mock.patch.dict(os.environ, {"ODDS_API_KEY": ""}):
            odds = quiet(E.fetch_odds, ds.teams, {(1, 2), (3, 4)}, got())
        self.assertEqual((list(odds), odds[(1, 2)]["lh"], odds[(1, 2)]["n"]), ([(1, 2)], 1.5, None))

    def test_referees_and_closing_odds_from_the_store(self):
        ds = league()
        ds.shots["pen"] = False
        r = ds.fixtures.iloc[0]
        rows = [dict(d="x", h=f"Club {r.team_h}", a=f"Club {r.team_a}", ref="M Oliver", yel=4, red=0, fouls=20, lh=1.4, la=1.0)]
        joined = E.match_results_file(E.load_results_file(E.SEASON, None, dict(seasons={E.SEASON: dict(rows=rows)})), ds)
        self.assertEqual(list(joined), [r.id])
        table, mean = E.referee_table([(ds, joined)])
        self.assertEqual((table["M Oliver"]["n"], mean["yel"]), (1, 4))
        with mock.patch.object(E, "fixture_lambdas", return_value=(1.6, 1.2)):
            ds.results_odds = joined
            self.assertEqual(E.odds_rows_for(ds, None, r.event), [(1.6, 1.4, 2), (1.2, 1.0, 1)])
        saved, lg = E.saved_referees(json.loads((F.ROOT / F.STORE).read_text()))             # until the first download
        self.assertGreater(len(saved), 20)
        self.assertEqual(set(next(iter(saved.values()))), {"n", "pens", "yel", "red", "fouls", "raw_pens"})
        self.assertEqual(E.saved_referees({}), ({}, None))

    def test_a_developers_old_cache_still_works(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(E, "_fetch_csv", side_effect=AssertionError("must not download")):
            self.assertEqual(E.load_results_file(E.SEASON, Path(d), {}), [])
            url = E.FD_SEASON.format(code=E.season_code(E.SEASON))
            Path(d, E.hashlib.md5(url.encode()).hexdigest() + ".csv").write_text(pd.DataFrame(self.RAW).to_csv(index=False))
            self.assertEqual(E.load_results_file(E.SEASON, Path(d), {})[0]["ref"], "M Oliver")

    def test_a_damaged_store_never_stops_a_run(self):
        with tempfile.TemporaryDirectory() as d:
            for text in (None, "", "{", "[1]"):
                if text is not None:
                    Path(d, "s.json").write_text(text)
                self.assertEqual(quiet(E.fd_store, Path(d, "s.json")), {})


class OddsRecord(unittest.TestCase):
    BOOK = dict(lh=1.5, la=1.0, ph=.5, pd=.25, pa=.25, po=.5, n=20, src="The Odds API (20 bookmakers)", date="x")

    def data(self, at, books):
        return dict(meta=dict(generated=at, gws=[17], model_version="m", odds=dict(weight=.5), deadlines=[dict(gw=17, at="2026-12-26T11:00:00+00:00")]),
                    fixtures=[dict(gw=17, h=h, a=h + 1, ko="k", mh=1.4, ma=1.1, lh=9, la=9, book=b) for h, b in books.items()] + [dict(gw=18, h=1, a=2, book=self.BOOK, mh=1, ma=1)])

    def test_saved_until_the_deadline_and_a_gap_keeps_the_last_figures(self):
        with tempfile.TemporaryDirectory() as d:
            at = lambda s: pd.Timestamp(s)
            quiet(E.save_odds_record, d, self.data("2026-12-25T08:00+00:00", {1: self.BOOK, 3: self.BOOK, 5: None}), at("2026-12-25T08:05Z"))
            quiet(E.save_odds_record, d, self.data("2026-12-26T09:00+00:00", {1: dict(self.BOOK, lh=1.7), 3: None, 5: None}), at("2026-12-26T09:05Z"))
            self.assertIsNone(quiet(E.save_odds_record, d, self.data("2026-12-26T10:59+00:00", {1: dict(self.BOOK, lh=9)}), at("2026-12-26T11:00Z")))
            got = json.loads(Path(d, "odds_gw17.json").read_text())
            self.assertEqual([(m["h"], m["lh"], m["at"][8:10]) for m in got["matches"]], [(1, 1.7, "26"), (3, 1.5, "25")])
            m = got["matches"][0]
            self.assertEqual((m["n"], m["mh"], m["ma"], got["weight"]), (20, 1.4, 1.1, .5))
            self.assertNotIn("book", m)
            self.assertEqual(list(Path(d).glob("gw*.json")), [])                             # never mistaken for a projections file


    def test_the_first_figures_are_kept_and_put_beside_todays(self):
        with tempfile.TemporaryDirectory() as d:
            at = lambda s: pd.Timestamp(s)
            now = lambda s, books: self.data(s, books)
            # a file from before the first figures were kept: its own figures become the first
            Path(d, "odds_gw17.json").write_text(json.dumps(dict(gw=17, matches=[dict(h=1, a=2, at="2026-12-22T08:00+00:00", ko="k", lh=1.3, la=1.1, ph=.45, pd=.27, pa=.28, n=20, src="The Odds API (20 bookmakers)", mh=1, ma=1)])))
            quiet(E.save_odds_record, d, now("2026-12-23T08:00+00:00", {1: self.BOOK, 3: self.BOOK}), at("2026-12-23T08:05Z"))
            data = now("2026-12-25T08:00+00:00", {1: dict(self.BOOK, ph=.55, src="The Odds API (22 bookmakers)"), 3: dict(self.BOOK, src="football-data.co.uk"), 5: self.BOOK, 7: None})
            quiet(E.save_odds_record, d, data, at("2026-12-25T08:05Z"))
            got = {m["h"]: m for m in json.loads(Path(d, "odds_gw17.json").read_text())["matches"]}
            self.assertEqual((got[1]["ph"], got[1]["first"]["ph"], got[1]["first"]["at"]), (.55, .45, "2026-12-22T08:00+00:00"))
            self.assertEqual((got[3]["first"]["at"][:10], got[5]["first"]["at"][:10]), ("2026-12-23", "2026-12-25"))
            self.assertEqual(E.add_first_odds(d, data), 1)
            f = {x["h"]: x["book"] for x in data["fixtures"] if x["gw"] == 17}
            self.assertEqual(f[1]["was"], dict(at="2026-12-22T08:00+00:00", ph=.45, pd=.27, pa=.28))
            self.assertNotIn("was", f[3])                 # another source: not a move
            self.assertNotIn("was", f[5])                 # today's are the first
            self.assertEqual(E.add_first_odds(None, data), 0)
            Path(d, "odds_gw17.json").write_text("{")
            self.assertEqual(quiet(E.add_first_odds, d, data), 0)


class Calendar(unittest.TestCase):
    CODES = {3: 1, 7: 2, 8: 6, 94: 4}

    def cups(self, *files):
        base = {("FA%20Cup", 21): "match_id,home_team,away_team,kickoff_time,finished\n"
                "26-27-fa-cup-bradford-city-vs-arsenal-2027-01-08,,3,2027-01-08T19:45:00,False\n"
                "26-27-fa-cup-chelsea-vs-brentford-2027-01-09,8,94,2027-01-09T15:00:00,False\n",
                ("Champions%20League", 22): "match_id,home_team,away_team,kickoff_time,finished\n"
                "26-27-champions-league-aston-villa-vs-fc-porto-2026-09-08,7,503,2027-01-19T20:00:00,False\n"
                "26-27-champions-league-odd-name,3,,2027-01-20T20:00:00,False\n"}
        read = lambda url, cache, *a: next((pd.read_csv(io.StringIO(t)) for (c, g), t in base.items() if url.endswith(f"/{c}/GW{g}/matches.csv")), pd.DataFrame())
        with mock.patch.object(E, "_read", read):
            return E.load_cups("x", None, self.CODES)[0]

    def test_every_match_once_with_clubs_or_names(self):
        t = lambda s: pd.Timestamp(s, tz="UTC")
        ds = NS(cups=self.cups(), fixtures=pd.DataFrame([dict(event=18, team_h=1, team_a=2, kickoff=t("2026-12-29T20:00")), dict(event=17, team_h=1, team_a=4, kickoff=t("2026-12-10T20:00")),
                                                         dict(event=30, team_h=2, team_a=1, kickoff=pd.NaT)]))
        c = E.calendar_export(ds, t("2026-12-30T12:00"))
        self.assertEqual(c["cups_to"], "2027-01-20T20:00Z")
        self.assertEqual(c["matches"], [
            dict(ko="2026-12-29T20:00Z", c="PL", h=1, a=2, gw=18), dict(ko="2027-01-08T19:45Z", c="FA", h="Bradford City", a=1),
            dict(ko="2027-01-09T15:00Z", c="FA", h=6, a=4), dict(ko="2027-01-19T20:00Z", c="UCL", h=2, a="Porto"),
            dict(ko="2027-01-20T20:00Z", c="UCL", h=1, a="To be decided")])

    def test_no_cup_matches_or_broken_data_never_stop_a_run(self):
        t = pd.Timestamp("2026-12-30T12:00", tz="UTC")
        empty = NS(cups=pd.DataFrame(columns=["match", "comp", "team", "kickoff", "finished"]), fixtures=pd.DataFrame(columns=["event", "team_h", "team_a", "kickoff"]))
        self.assertEqual(E.calendar_export(empty, t), dict(cups_to=None, matches=[]))
        self.assertIsNone(quiet(E.calendar_export, NS(), t))

    def test_club_names(self):
        for slug, name in (("fc-porto", "Porto"), ("paris-saint-germain", "PSG"), ("sabah-fk", "Sabah"), ("lillestrøm", "Lillestrøm"), ("exeter-city", "Exeter City")):
            self.assertEqual(E.club_label(slug), name)

    def test_numbers_for_badges_and_photos(self):
        self.assertEqual([E.code_number(x) for x in (223094, 14.0, "94", None, float("nan"), "", 0)], [223094, 14, 94, None, None, None, None])


class WhoStarts(unittest.TestCase):
    """engine/flag_watch.py: flags, predicted line-ups, and scoring both."""
    DL = dt.datetime(2026, 12, 26, 11, tzinfo=dt.timezone.utc)

    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        first = "Al Bo Cy Di Ed Fy Gus Hal Ian Jo Kit Lou".split()
        last = "Ash Birch Cedar Drake Elm Finch Gorse Hazel Ivy Jay Kerr Lark".split()
        self.players = [dict(id=c * 100 + k, t=c, pos=1 if k in (0, 11) else 2 + k % 3, n=last[k] + "abcd"[c], fn=f"{first[k]} {last[k]}{'abcd'[c]}", st="a",
                             p60=0.95 - k / 20, av=[1.0], mins=80, next=dict(rot=1.0)) for c in (1, 2) for k in range(12)]
        self.D = dict(meta=dict(gws=[17], generated="2026-12-25T08:00+00:00", deadlines=[dict(gw=17, at="2026-12-26T11:00:00+00:00")]),
                      teams=[dict(id=1, name="Man City", short="MCI"), dict(id=2, name="Spurs", short="TOT")], players=self.players)
        self.boot = dict(events=[dict(id=17, deadline_time="2026-12-26T11:00:00Z", finished=False, data_checked=False)],
                         elements=[dict(id=p["id"], team=p["t"], element_type=p["pos"], first_name=p["fn"].split()[0], second_name=p["fn"].split()[1], web_name=p["n"],
                                        status="a", chance_of_playing_next_round=None, news_added=None) for p in self.players])
        self.boot["elements"][3].update(status="d", chance_of_playing_next_round=75, news_added="2026-12-20T09:30:11.123Z")

    def at(self, **before):
        return lambda: self.DL - dt.timedelta(**before)

    def names(self, club, skip=11):
        return [p["fn"] for p in self.players if p["t"] == club and p["id"] % 100 != skip]

    def test_flags_until_the_deadline(self):
        s = quiet(W.save_flags, self.D, self.boot, self.at(hours=5), self.dir)
        self.assertEqual(s["flags"], {"103": ["d", 75, "2026-12-20T09:30"]})
        self.assertEqual(s["starters"]["100"][:3], [1, 1, .95])
        quiet(W.save_flags, self.D, self.boot, self.at(hours=1), self.dir)
        self.assertIsNone(quiet(W.save_flags, self.D, self.boot, self.at(hours=0), self.dir))
        self.assertEqual(json.loads((self.dir / "gw17.json").read_text())["saved"], "2026-12-26T10:00:00Z")      # the last one before it stands
        later = dict(self.D, meta=dict(self.D["meta"], deadlines=[]))
        self.assertIsNone(quiet(W.save_flags, later, None, self.at(hours=1), self.dir / "x"))                    # no deadline known: not safe
        self.assertEqual(quiet(W.save_flags, self.D, None, self.at(hours=1), self.dir / "y")["source"], "our last data run")

    def test_names_are_matched_or_left_alone(self):
        squad = [dict(id=i, names=n) for i, n in enumerate([["Bruno Borges Fernandes", "B.Fernandes"], ["Martin Ødegaard", "Ødegaard"], ["Lewis Miley", "L.Miley"], ["Mason Miley", "Miley"],
                 ["Gabriel dos Santos Magalhães", "Gabriel"], ["Gabriel Fernando de Jesus", "G.Jesus"], ["Matthew Cash", "Cash"], ["Heung-Min Son", "Son"], ["Jacob Murphy", "J.Murphy"], ["Alex Murphy", "A.Murphy"]])]
        for name, want in (("Bruno Fernandes", 0), ("B. Fernandes", 0), ("Martin Odegaard", 1), ("M. Ødegaard", 1), ("Lewis Miley", 2), ("L. Miley", 2), ("Miley", None), ("Gabriel", 4),
                           ("Gabriel Magalhaes", 4), ("Gabriel Jesus", 5), ("Matty Cash", 6), ("Paul Cash", None), ("Son Heung-min", 7), ("Murphy", None), ("J. Murphy", 8), ("Ben Murphy", None),
                           ("Erling Haaland", None), ("", None), ("?", None)):
            self.assertEqual(W.match_name(name, squad), want, name)

    def shapes(self):
        a, b = self.names(1), self.names(2)
        people = lambda ns: [dict(id=9000 + i, name=n, position="M", start_pct=90 - i) for i, n in enumerate(ns)]
        parts = dict(GK=people(a)[:1], DEF=people(a)[1:5], MID=people(a)[5:9], FWD=people(a)[9:])
        return dict(
            listed=dict(meta=dict(gameweek=17), data=[dict(club="Manchester City", formation="4-3-3", starters=people(a), bench=people(b)[:7]), dict(club="tottenham-hotspur", starters=people(b))]),
            by_slug=dict(data={"man-city": dict(startingXI=a), "spurs": dict(startingXI=b)}),
            by_position=dict(data=[dict(team=dict(name="Man City", slug="man-city"), lineup=parts), dict(team=dict(name="Spurs"), lineup=dict(starters=people(b)))]),
            by_match=dict(data=[dict(home_team="Man City", away_team="Spurs", lineups=dict(home=dict(coach="x", starters=people(a)), away=dict(coach="y", starters=people(b))))]),
            whole_squad=[dict(slug="man-city", players=[dict(n, is_starter=True) for n in people(a)] + [dict(name="Lou Larkb", is_starter=False)]), dict(slug="spurs", players=people(b))])

    def test_any_likely_shape_can_be_read(self):
        for kind, reply in self.shapes().items():
            with self.subTest(kind):
                s = quiet(W.save_lineups, self.D, self.boot, self.at(hours=5), lambda: reply, self.dir / kind)
                self.assertEqual({c: sorted(x["ids"]) for c, x in s["clubs"].items()}, {str(c): [c * 100 + k for k in range(11)] for c in (1, 2)})
                self.assertEqual([x["missing"] for x in s["clubs"].values()], [[], []])
        self.assertEqual(s["clubs"]["1"]["start"]["100"], .9)

    def test_unknown_names_are_logged_never_guessed(self):
        ns = self.names(1)
        ns[4], ns[7] = "Zed Nobody", ns[2]                                                    # a stranger, and one player named twice
        s = quiet(W.save_lineups, self.D, self.boot, self.at(hours=5), lambda: [dict(club="Man City", xi=ns), dict(club="Real Madrid", xi=ns), dict(club="Spurs", xi=ns[:9])], self.dir)
        self.assertEqual(s["clubs"]["1"]["missing"], [ns[2], "Zed Nobody", ns[2]])
        self.assertEqual(len(s["clubs"]["1"]["ids"]), 8)
        self.assertEqual(list(s["clubs"]), ["1"])
        for said in ("Zed Nobody", "unknown club", "TOT has 9 names"):
            self.assertIn(said, quiet.log)

    def test_only_close_to_the_deadline_and_never_after_it(self):
        asked = []
        get = lambda: asked.append(1) or self.shapes()["listed"]
        for before in (dict(hours=37), dict(hours=0), dict(hours=-1)):
            self.assertIsNone(quiet(W.save_lineups, self.D, self.boot, self.at(**before), get, self.dir))
        self.assertEqual(asked, [])
        clock = iter([self.DL - dt.timedelta(seconds=5), self.DL + dt.timedelta(seconds=5)])     # the reply took too long
        self.assertIsNone(quiet(W.save_lineups, self.D, self.boot, lambda: next(clock), get, self.dir))
        self.assertEqual(len(asked), 1)
        other = dict(self.shapes()["listed"], meta=dict(gameweek=16))
        self.assertIsNone(quiet(W.save_lineups, self.D, self.boot, self.at(hours=5), lambda: other, self.dir))   # last week's elevens
        self.assertIsNone(quiet(W.save_lineups, self.D, self.boot, self.at(hours=5), lambda: dict(error=dict(code=1)), self.dir))
        self.assertIn("error: {code}", quiet.log)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_thinner_reply_keeps_the_clubs_saved_before(self):
        quiet(W.save_lineups, self.D, self.boot, self.at(hours=5), lambda: self.shapes()["listed"], self.dir)
        s = quiet(W.save_lineups, self.D, self.boot, self.at(hours=2), lambda: [dict(club="Spurs", xi=self.names(2, skip=0))], self.dir)
        self.assertEqual({c: x["at"][11:13] for c, x in s["clubs"].items()}, {"1": "06", "2": "09"})
        self.assertIn(211, s["clubs"]["2"]["ids"])

    def test_scoring(self):
        fl, ln = self.dir / "f", self.dir / "l"
        quiet(W.save_flags, self.D, self.boot, self.at(hours=5), fl)
        # their City eleven has one wrong; their Spurs eleven has a name we couldn't place, so it isn't compared
        quiet(W.save_lineups, self.D, self.boot, self.at(hours=5), lambda: [dict(club="Man City", xi=self.names(1, skip=5)), dict(club="Spurs", xi=self.names(2)[:10] + ["Zed Nobody"])], ln)
        live = dict(elements=[dict(id=p["id"], stats=dict(starts=int(p["id"] % 100 != 11), minutes=60)) for p in self.players])
        calls = []
        get = lambda path: calls.append(path) or live
        self.assertIsNone(quiet(W.report, self.D, self.boot, get, fl, ln))                    # not finished yet
        done = dict(self.boot, events=[dict(self.boot["events"][0], finished=True, data_checked=True)])
        self.assertEqual(quiet(W.report, self.D, done, get, fl, ln), [(17, [[1, 11, 10], [2, 11, None]])])
        quiet(W.report, self.D, done, get, fl, ln)
        self.assertEqual(calls, ["event/17/live/"])                                            # asked once, then kept
        text = (ln / "report.md").read_text()
        self.assertIn("ours **11.00 (100%)**, theirs **10.00 (91%)** over 1", text)
        self.assertIn("https://touchlinewire.com", text)

    def test_double_gameweeks_are_left_out(self):
        el = [dict(id=i, stats=dict(starts=2 if i == 1 else 1)) for i in range(1, 12)] + [dict(id=i, stats=dict(starts=1)) for i in range(21, 32)] + [dict(id=40, stats=dict(starts=1))]
        self.assertEqual(list(W.who_started(dict(elements=el), {str(i): 1 if i < 20 else 2 if i < 40 else 3 for i in range(50)})), ["2"])


class MatchesFile(unittest.TestCase):
    """site/matches.json: a player's matches and the points from each part."""
    def ds(self, double=False):
        fx = [dict(id="a", event=1, team_h=1, team_a=2, finished=True, hs=2.0, **{"as": 1.0}), dict(id="b", event=2, team_h=3, team_a=1, finished=True, hs=0.0, **{"as": 0.0})]
        if double:
            fx.append(dict(id="c", event=2, team_h=1, team_a=4, finished=True, hs=3.0, **{"as": 0.0}))
        row = lambda **k: {**dict(element=7, team=1, was_home=True, minutes=90, starts=1, goals_scored=0, assists=0, clean_sheets=0, goals_conceded=0, saves=0, bonus=0,
                                  yellow_cards=0, red_cards=0, own_goals=0, penalties_saved=0, penalties_missed=0, defensive_contribution=0, xg=0.0, xa=0.0), **k}
        hist = pd.DataFrame([row(event=2, opp=3, was_home=False, fixture="b", minutes=70, clean_sheets=1, defensive_contribution=10, event_points=8),
                             row(event=1, opp=2, fixture="a", goals_scored=1, goals_conceded=3, yellow_cards=1, xg=0.456, event_points=6),
                             row(element=8, event=1, opp=2, fixture="a", minutes=0, starts=0, event_points=0)], index=[5, 9, 2])
        return NS(hist=hist, fixtures=pd.DataFrame(fx), players=pd.DataFrame(dict(id=[7, 8], element_type=[2, 3])), season="2026-2027")

    def test_rows(self):
        p = E.matches_export(self.ds())["p"]
        self.assertEqual(list(p), [7])                                             # someone who hasn't played is left out
        first, second = p[7]
        self.assertEqual(first, [1, 2, 1, 2, 1, 90, 1, 6, 1, 0, 0.46, 0.0, 0, 1, 2, 6, 0, 0, -1, 0, 0, 0, -1])
        self.assertEqual(second[:7], [2, 3, 0, 0, 0, 70, 1])                       # away: his own team's goals come first
        for r in p[7]:
            self.assertEqual(sum(r[14:]), r[7])
        json.dumps(p, allow_nan=False)

    def test_double(self):
        self.assertEqual([r[13] for r in E.matches_export(self.ds(double=True))["p"][7]], [1, 2])


class LiveBonus(unittest.TestCase):
    """engine/live.py: provisional bonus is worked out per match and never added to FPL's own."""
    def match(self, i, bps, minutes=60, bonus=(), started=True):
        return dict(id=i, started=started, minutes=minutes, stats=[dict(identifier="bps", h=[dict(element=e, value=v) for e, v in bps], a=[]),
                                                                   dict(identifier="bonus", h=[dict(element=e, value=v) for e, v in bonus], a=[])])

    def test_breakdown(self):
        import live
        st = lambda i, v, p: dict(identifier=i, value=v, points=p)
        self.assertEqual(live.breakdown([dict(fixture=1, stats=[st("minutes", 90, 2), st("goals_conceded", 3, -1), st("saves", 2, 0), st("defensive_contribution", 11, 2)]), dict(fixture=2, stats=[st("minutes", 0, 0)])]),
                         [[1, "m", 90, 2, "gc", 3, -1, "d", 11, 2]])
        self.assertEqual(live.breakdown(None), [])
        relay = (Path(live.__file__).resolve().parents[1] / "worker/src/live.js").read_text(encoding="utf-8")
        for name, code in live.CODES.items():                     # the relay and the backup must use the same codes
            self.assertIn(f'{name}: "{code}"', relay)

    def test_rules(self):
        top = [(1, 30), (2, 20), (3, 20), (4, 5)]
        self.assertEqual(V.bonus_to_add([self.match(1, top)], []), {1: 3, 2: 2, 3: 2})
        self.assertEqual(V.bonus_to_add([self.match(1, top, minutes=19)], []), {})
        # FPL lists its own first and adds it to the players' points later; or it's in a player's bonus but not in the breakdown
        self.assertEqual(V.bonus_to_add([self.match(1, top, bonus=[(1, 3)])], []), {1: 3})
        had = lambda b, *m: [dict(id=1, stats=dict(bonus=b), explain=[dict(fixture=i, stats=[]) for i in m])]
        self.assertEqual(V.bonus_to_add([self.match(1, top, bonus=[(1, 3)])], had(3, 1)), {})
        self.assertEqual(V.bonus_to_add([self.match(1, top)], had(3, 1)), {})
        double = [self.match(1, top), self.match(2, [(1, 40), (9, 10)])]
        self.assertEqual(V.bonus_to_add(double, []), {1: 6, 2: 2, 3: 2, 9: 2})
        given = [dict(id=1, explain=[dict(fixture=1, stats=[dict(identifier="bonus", points=3, value=3)])])]
        self.assertEqual(V.bonus_to_add(double, given), {1: 3, 9: 2})      # FPL's for match 1, ours for match 2
        self.assertEqual(V.bonus_to_add(double, had(3, 1, 2)), {1: 3, 2: 2, 3: 2, 9: 2})


class Game:
    """A made-up FPL with 100,000 managers in gameweek 17. when: "early" (its table is still last week's), "start" (the table has moved on
    but nobody has a point), "late" (matches on: totals and ranks move, hits are off the totals) or "over" (auto-subs made too)."""
    N, SHIFT = 100_000, 7919

    def __init__(self, when, deep=True, broken=None):
        rng = np.random.default_rng(5)
        self.when, self.deep, self.broken, self.asked = when, deep, broken, []
        n = self.N
        self.prior = np.sort(rng.normal(900, 90, n).round().astype(int))[::-1]                 # total after GW16, by rank
        self.cost = np.where(rng.random(n) < .15, rng.choice([4, 8], n), 0)
        on = when in ("late", "over")
        self.pts = np.clip(rng.normal(60 - 6 * np.log10(np.arange(1, n + 1)), 12), 5, None).round().astype(int) if on else np.zeros(n, int)
        self.total = self.prior + self.pts - (self.cost if on else 0)
        self.table = np.arange(n) if when == "early" else np.argsort(-self.total, kind="stable")
        self.now = np.empty(n, int)
        self.now[self.table] = np.arange(1, n + 1)

    def id(self, k):                      # manager IDs say nothing about rank
        return int((k * self.SHIFT) % self.N) + 1_000_001

    def who(self, i):
        return (i - 1_000_001) * pow(self.SHIFT, -1, self.N) % self.N if 1_000_001 <= i <= 1_000_000 + self.N else None

    def squad(self, k):
        return [1000 + (k // 10 ** d) % 10 + 10 * d for d in range(5)] + list(range(1, 11))   # his number, hidden in his team

    def get(self, url):
        path = url.split("/api/")[1]
        self.asked.append(path)
        if self.broken and self.broken(path):
            return 503, None
        if path.startswith("bootstrap"):
            return 200, dict(total_players=self.N, events=[dict(id=17, is_current=True, finished=False, data_checked=False)])
        if path.startswith("leagues"):
            p = int(path.split("=")[1])
            if not self.deep and p > 1200:
                return 500 if p % 2 else 200, dict(standings=dict(page=1, results=[]))
            part = self.table[(p - 1) * 50:p * 50]
            early = self.when == "early"
            return 200, dict(standings=dict(page=p, results=[dict(entry=self.id(int(k)), entry_name="Secret FC", player_name="A Person", rank=(p - 1) * 50 + j + 1,
                             last_rank=int((k * 31) % self.N) + 1 if early else int(k) + 1, total=int(self.total[k]), event_total=55 if early else int(self.pts[k])) for j, k in enumerate(part)]))
        k = self.who(int(path.split("/")[1]))
        if k is None:
            return 404, None
        if "history" in path:
            return 200, dict(current=[dict(event=16, overall_rank=k + 1, total_points=int(self.prior[k])), dict(event=17, overall_rank=int(self.now[k]), total_points=int(self.total[k]))])
        p = self.squad(k)
        picks = [dict(element=e, position=j + 1, is_captain=j == 9, is_vice_captain=j == 8) for j, e in enumerate(p)]
        subs = []
        if self.when == "over":           # FPL has swapped the first two subs in, one after the other
            for a, b in ((2, 11), (5, 12)):
                picks[a]["element"], picks[b]["element"] = picks[b]["element"], picks[a]["element"]
                subs.append(dict(element_out=p[a], element_in=p[b]))
        return 200, dict(active_chip="3xc" if k % 7 == 0 else None, automatic_subs=subs, picks=picks,
                         entry_history=dict(event=17, points=int(self.pts[k]), total_points=int(self.total[k]), event_transfers_cost=int(self.cost[k])))


class RankSample(unittest.TestCase):
    """engine/rank_sample.py against the made-up FPL: the same answer whenever it runs."""
    def run_it(self, game, site=None, **kw):
        t = [0.0]                         # pretend time, so the polite pauses take none

        def sleep(s):
            t[0] += s
        self.took = t
        out = Path(tempfile.mkdtemp()) / "ranksample.json"
        get = (lambda u: site if "ranksample.json" in u else game.get(u)) if site else game.get
        said = None
        try:
            said = quiet(R.run, out, "https://site/" if site else None, get, seed=3, reader=lambda g, m: R.Reader(g, m, clock=lambda: t[0], sleep=sleep), **kw)
        finally:
            self.log = quiet.log
            self.file = json.loads(out.read_text()) if out.exists() else None
        return said

    def check(self, g, fewest=1000):
        d = self.file
        self.assertEqual((d["v"], d["gw"], d["managers"]), (1, 17, g.N))
        self.assertGreater(len(d["teams"]), fewest)
        low = []
        for rank, total, cost, chip, cap, vice, p in d["teams"]:
            k = sum((e - 1000) % 10 * 10 ** ((e - 1000) // 10) for e in p if e >= 1000)
            self.assertEqual(p, g.squad(k))                                                    # in line-up order, FPL's auto-subs undone
            self.assertEqual((rank, total, cost, chip), (int(float(f"{k + 1:.3g}")), g.prior[k], g.cost[k], "t" if k % 7 == 0 else ""))
            self.assertEqual((cap, vice), (p[9], p[8]))
            low.append(g.pts[k] - (60 - 6 * math.log10(k + 1)))
        if g.pts.any():                                                                        # drawn by the old rank, so not better or worse than their neighbours
            self.assertLess(abs(np.mean(low)), 1.5)
        for a, b in zip(d["curve"], d["curve"][1:]):
            self.assertTrue(a[0] > b[0] and a[1] < b[1])
        self.assertEqual(d["curve"][-1][1], g.N)
        for t, r in d["curve"][100:-1:20]:
            true = int((g.prior > t).sum()) + 1
            self.assertLess(abs(math.log10(r / true)), 0.05, (t, r, true))
        return d

    def test_whenever_it_runs(self):
        for when in ("early", "start", "late", "over"):
            with self.subTest(when):
                g = Game(when)
                self.assertIn("made", self.run_it(g))
                self.check(g)
                self.assertLess(self.took[0], 540)

    def test_nothing_about_managers(self):
        g = Game("late")
        self.run_it(g)
        text = json.dumps(self.file)
        ids = {i.split("/")[1] for i in g.asked if i.startswith("entry/")}
        self.assertGreater(len(ids), 1000)
        for x in ("Secret", "Person", "entry", *ids):
            self.assertNotIn(x, text)
            self.assertNotIn(x, self.log)

    def test_bottom_pages_refused(self):
        g = Game("start", deep=False)
        with mock.patch.object(R, "SURE", 1200), mock.patch.object(R.random.Random, "sample", lambda s, pop, k: [g.id(s.randrange(g.N)) if j % 5 else 5 for j in range(k)]):
            self.run_it(g)
        self.check(g, 900)
        self.assertIn("at random", self.log)

    def test_deep_pages_always_reach_the_bottom(self):
        # the last page read is a random one of the last strip: never so high up that the random managers are asked for as well
        for n in (9_000_000, 11_391_203, 13_000_000):
            for seed in range(300):
                last = -(-n // R.PER_PAGE)
                self.assertGreater(max(p for p, _ in R.plan_pages(last, R.random.Random(seed))) * R.PER_PAGE, R.DEEP * n)

    def test_totals_moving_apart(self):
        g = Game("late")
        real = g.get

        def get(u):                       # points already live, totals not yet
            code, d = real(u)
            if d and "picks" in d:
                d["entry_history"]["total_points"] -= 7
            return code, d
        g.get = get
        self.run_it(g)
        self.check(g, 700)
        self.assertIn("every manager", self.log)
        self.assertLessEqual(self.took[0], 541)

    def test_no_file(self):
        fresh = dict(gw=17, teams=[[1]])
        g = Game("late")
        self.assertIn("already", self.run_it(g, site=(200, fresh)))
        self.assertEqual((self.file, len(g.asked)), (fresh, 1))
        self.assertIn("made", self.run_it(Game("start"), site=(200, dict(gw=16, teams=[[1]]))))
        self.assertIn("kept", self.run_it(Game("late", broken=lambda p: True), site=(200, fresh)))
        self.assertEqual(self.file, fresh)
        for broken, why in ((lambda p: "picks" in p, "too many errors"), (lambda p: "leagues" in p, "too many errors")):
            with self.assertRaisesRegex(R.Stop, why):
                self.run_it(Game("late", broken=broken))
            self.assertIsNone(self.file)
        shut = Game("early")
        real = shut.get
        shut.get = lambda u: (404, None) if "picks" in u else real(u)
        with self.assertRaisesRegex(R.Stop, "open yet"):
            self.run_it(shut)
        for ev, why in ((dict(id=17, is_current=False), "no gameweek"), (dict(id=17, is_current=True, finished=True, data_checked=True), "is over")):
            odd = Game("late")
            odd.get = lambda u, ev=ev: (200, dict(total_players=5, events=[ev]))
            self.assertIn(why, self.run_it(odd))
            self.assertIsNone(self.file)

    def test_never_fails_the_run_or_names_anyone(self):
        with mock.patch.object(R, "run", side_effect=RuntimeError("entry/1234567/")), mock.patch.object(sys, "argv", ["x"]):
            quiet(R.main)
        self.assertIn("RuntimeError", quiet.log)
        self.assertNotIn("1234567", quiet.log)


class ExtraAssists(unittest.TestCase):
    """The switch for counting forwards' assists at FPL's rate in expected points. It ships off."""
    def points(self, pos, where):
        r = {**E.default_rates(pos), "share_g": 0.3, "share_a": 0.08, "emins": 80.0, "p60": 0.9, "p1": 0.05}
        with mock.patch.object(E, "ASSIST_FACTOR_IN_POINTS", where):
            return E.fixture_points(r, 1.6, 1.2, 1.0, 1.0)

    def test_off_by_default_and_only_forwards_when_on(self):
        self.assertEqual(E.ASSIST_FACTOR_IN_POINTS, set())
        for pos in (1, 2, 3, 4):
            off, d0 = self.points(pos, set())
            on, d1 = self.points(pos, {4})
            k = 1.43 if pos == 4 else 1.0
            self.assertAlmostEqual(off["assists"], 3 * 0.08 * 1.6 * 80 / 90)
            self.assertAlmostEqual(on["assists"], off["assists"] * k)
            self.assertEqual({a: b for a, b in on.items() if a != "assists"}, {a: b for a, b in off.items() if a != "assists"})
            self.assertEqual(d1["xa"], d0["xa"])                        # the xA shown stays plain xA
            (self.assertGreater if pos == 4 else self.assertEqual)(d1["ret"], d0["ret"])


class StartOfSeason(unittest.TestCase):
    """Where clubs and players start the season: last season's rating, and FPL's starting price in the minutes model."""

    @staticmethod
    def squad(costs, status=None, chance=None, snaps=None):
        n = len(costs)
        return NS(players=pd.DataFrame(dict(id=range(1, n + 1), team=1, element_type=3, now_cost=costs, status=status or ["a"] * n,
                                            chance_of_playing_next_round=chance or [None] * n)),
                  snaps=pd.DataFrame(snaps or [], columns=["gw", "id", "now_cost"]))

    def test_starting_price_is_the_first_one_listed(self):
        d = self.squad([6.4, 5.0], snaps=[(3, 1, 6.2), (1, 1, 6.0)])
        self.assertEqual(E.starting_prices(d), {1: 6.0, 2: 5.0})

    def test_the_dearest_four_midfielders_have_a_place(self):
        q = E.price_places(self.squad([9.0, 8.0, 7.0, 6.0, 5.5, 5.0]))
        self.assertEqual(q[4], 0)
        self.assertTrue(q[1] < q[2] < q[3] < 0 < q[5] < q[6])

    def test_an_injured_player_gives_up_his_place(self):
        q = E.price_places(self.squad([9.0, 8.0, 7.0, 6.0, 5.5], status=["i"] + ["a"] * 4, chance=[0] + [None] * 4))
        self.assertEqual(q[5], 0)
        self.assertGreater(q[1], 0)

    def test_price_counts_for_less_as_games_are_played(self):
        d = self.squad([9.0, 8.0, 7.0, 6.0, 5.5, 4.5])
        d.hist = pd.DataFrame([dict(element=i, event=e, minutes=m, starts=int(m >= 60)) for i in (1, 6) for e, m in enumerate((90, 20), 1)])
        gap = [(lambda m: m[1][1] - m[6][1])(E.minutes_model(d, gw)) for gw in (1, 5, 30)]        # the same record, only the price differs
        self.assertTrue(gap[0] > gap[1] > gap[2] >= 0)
        self.assertGreater(gap[0], 0.15)
        self.assertLess(gap[2], 0.01)

    def test_last_seasons_rating_leaves_the_settings_as_they_were(self):
        d = NS(team_prior={1: (2.0, 0.5)})
        was = E.TEAM_DECAY, E.TEAM_PRIOR_MATCHES
        with mock.patch.object(E, "team_model", lambda ds: (E.TEAM_DECAY, E.TEAM_PRIOR_MATCHES, ds.team_prior)):
            self.assertEqual(E.season_rating(d), (1.0, 0.01, {}))      # every match the same, and no old starting point mixed in
        self.assertEqual((E.TEAM_DECAY, E.TEAM_PRIOR_MATCHES, d.team_prior), (*was, {1: (2.0, 0.5)}))


class CalmRates(unittest.TestCase):
    """Goal and bonus rates that a few big games can't swing (CALM_GOALS, CALM_BONUS)."""

    def test_settings_cover_every_position(self):
        for x in (E.XG_PER, E.XG_PER_NOT_LAST):
            self.assertEqual({k: set(v) for k, v in x.items()}, {"shots": {2, 3, 4}, "box": {2, 3, 4}})
        for b in (E.BONUS_FROM_SHARES, E.BONUS_FROM_SHARES_NOT_LAST):
            self.assertEqual({k: len(v) for k, v in b.items()}, {1: 3, 2: 3, 3: 3, 4: 3})
        self.assertLess(sum(E.GOAL_EVIDENCE.values()), 1)

    def test_last_seasons_backtest_uses_and_restores_its_own_settings(self):
        now = lambda: [getattr(E, n) for n in E.SETTINGS_NOT_LAST]
        seen, shipped = [], now()
        with mock.patch.object(E, "backtest", lambda ds: seen.append(now())):
            E.backtest_last_season(NS(cups=pd.DataFrame([1])))
        self.assertEqual(seen, [[getattr(E, n + "_NOT_LAST") for n in E.SETTINGS_NOT_LAST]])
        self.assertEqual(now(), shipped)
        self.assertTrue(all(a != b for a, b in zip(seen[0], shipped)))

    def test_only_the_dearest_players_are_judged_on_their_own_record(self):
        w = E.own_record_weight
        self.assertEqual([w(p) for p in (None, 4.5, 10.0, 11.0, 12.0, 15.5)], [0.0, 0.0, 0.0, 0.5, 1.0, 1.0])
        with mock.patch.object(E, "OWN_RECORD_PRICE", None):
            self.assertEqual(w(15.5), 0.0)


class CrowdMinutes(unittest.TestCase):
    """What managers know about minutes (crowd_minutes)."""
    def ds(self, status=("a", "a", "a"), **kw):
        P = pd.DataFrame([dict(id=i, element_type=3, selected_by_percent="12.0", status=s, transfers_in_event=a, transfers_out_event=b)
                          for i, s, a, b in zip((1, 2, 3), status, (900000, 0, 0), (0, 900000, 0))])
        return NS(**{**dict(players=P, managers=10_000_000), **kw})

    def rates(self):
        return {i: dict(p60=0.5, p1=0.3, emins=0.5 * E.MINS_IF_START + 0.3 * E.MINS_IF_SUB) for i in (1, 2, 3)}

    def test_ownership_change_live_and_in_a_rerun(self):
        live = E.own_changes(self.ds())
        self.assertAlmostEqual(live[1], math.log(12 / 3))          # 9% of managers bought him this week
        self.assertAlmostEqual(live[2], math.log(12 / 21))
        self.assertEqual(live[3], 0.0)
        self.assertAlmostEqual(E.own_changes(self.ds(own_before={1: 6.0, 2: 12.0}))[1], math.log(2))
        for n in (None, 0):
            self.assertEqual(set(E.own_changes(self.ds(managers=n)).values()), {0.0})        # not known: no change, never an error

    def test_bought_up_sold_down_and_still_a_chance(self):
        r = self.rates()
        E.crowd_minutes(self.ds(), r)
        self.assertGreater(r[1]["p60"], r[3]["p60"])
        self.assertLess(r[2]["p60"], r[3]["p60"])
        for v in r.values():
            self.assertTrue(0 <= v["p1"] and v["p60"] + v["p1"] <= 1 + 1e-9)
            self.assertAlmostEqual(v["emins"], v["p60"] * E.MINS_IF_START + v["p1"] * E.MINS_IF_SUB)

    def test_sold_because_he_is_out_says_nothing_about_his_place(self):
        r = self.rates()
        E.crowd_minutes(self.ds(status=("a", "i", "a")), r)
        self.assertEqual(r[2]["p60"], r[3]["p60"])

    def test_nothing_when_ownership_is_unknown_or_he_has_no_chance(self):
        r, d = self.rates(), self.ds()
        E.crowd_minutes(NS(players=d.players.drop(columns="selected_by_percent")), r)
        d.players["selected_by_percent"] = None
        E.crowd_minutes(d, r)
        self.assertEqual({v["p60"] for v in r.values()}, {0.5})
        r[1]["p60"] = 0.0
        E.crowd_minutes(self.ds(), r)
        self.assertEqual(r[1]["p60"], 0.0)

    def test_words(self):
        c = dict(was=0.5, now=0.64, own=12.0, buy=0.3)
        self.assertEqual(E.crowd_words(c, 0.64), "We raised his chance of playing an hour from 50% to 64%, because managers are buying him and 12% of managers own him.")
        self.assertEqual(E.crowd_words({**c, "now": 0.3, "buy": -0.3}, 0.3), "We lowered his chance of playing an hour from 50% to 30%, because managers are selling him.")
        self.assertEqual(E.crowd_words({**c, "now": 0.55}, 0.55), "")
        self.assertEqual(E.crowd_words(c, 0.6), "")             # changed again since (a returning rival)
        self.assertEqual(E.crowd_words(None, 0.5), "")


class TeamNews(unittest.TestCase):
    """engine/news_watch.py: chances worked out from news articles, against FPL's flags and ours."""
    DL, at = WhoStarts.DL, WhoStarts.at

    def setUp(self):
        WhoStarts.setUp(self)

    def listed(self, k, chance=0, club="Man City", **about):
        p = self.players[k]
        return dict(player_id=p["id"], web_name=p["n"], team=club, status_code="d", chance_of_playing=75, news="SECRET Knock - 75% chance of playing",
                    gemini_intel={**dict(likelihood=chance, status="injured", manager_quote="SECRET he has no chance", tactical_summary="SECRET", source="BBC Sport", link="https://www.bbc.co.uk/sport/SECRET?x=1"), **about})

    def save(self, *people, reply=None, boot=None, **before):
        return quiet(N.save_news, self.D, self.boot if boot is None else boot, self.at(**(before or dict(hours=5))), lambda: reply or dict(meta={}, data=list(people)), self.dir / "n")

    def test_saves_chances_and_never_the_words(self):
        fpl_only = {**self.listed(5), "gemini_intel": None}
        s = self.save(self.listed(3, 0), self.listed(4, 50), fpl_only)
        self.assertEqual(s, {"103": dict(club=1, theirs=0, fpl=.75, site="bbc.co.uk"), "104": dict(club=1, theirs=.5, fpl=1.0, site="bbc.co.uk")})
        self.assertIn("3 players listed, 2 with an article behind them, 2 different from FPL, 0 left out", quiet.log)
        for text in ((self.dir / "n" / "gw17.json").read_text(), quiet.log):
            self.assertNotIn("SECRET", text); self.assertNotIn(self.players[3]["n"], text)

    def test_what_isnt_safe_is_left_out(self):
        wrong_name = dict(self.listed(6), web_name="Zed Nobody")
        bad = [self.listed(3, club="Spurs"), self.listed(3, club=None), wrong_name, dict(self.listed(7), player_id=9999), dict(self.listed(7), player_id="107"),
               *[self.listed(8, c) for c in (None, "0", True, -1, 101)], self.listed(8, link=None), self.listed(8, link="http://[bad"), self.listed(8, link="not a link"), "SECRET", None]
        self.assertEqual(self.save(*bad), {})
        self.assertIn("13 left out", quiet.log); self.assertNotIn("SECRET", quiet.log); self.assertNotIn("Nobody", quiet.log)

    def test_when_it_asks_and_what_an_empty_reply_does(self):
        for before in (dict(hours=49), dict(hours=0), dict(hours=-2)):
            self.assertIsNone(self.save(self.listed(3), **before))
        self.assertIsNone(self.save(self.listed(3), boot={}))                                   # no FPL, nothing to compare with
        self.assertTrue(self.save(self.listed(3), hours=40)); kept = (self.dir / "n" / "gw17.json").read_text()
        self.assertIsNone(self.save(reply=dict(data=[], error="SECRET"), hours=2)); self.assertIn("{data: [0 x -], error}", quiet.log); self.assertNotIn("SECRET", quiet.log)
        self.assertIsNone(self.save(reply=["SECRET"], hours=2))
        self.assertEqual((self.dir / "n" / "gw17.json").read_text(), kept)
        clock = iter([self.DL - dt.timedelta(seconds=5), self.DL + dt.timedelta(seconds=5)])
        self.assertIsNone(quiet(N.save_news, self.D, self.boot, lambda: next(clock), lambda: dict(data=[self.listed(3)]), self.dir / "n"))

    def test_scoring(self):
        fl, ln = self.dir / "f", self.dir / "l"
        again = lambda: quiet(N.report, None, None, self.dir / "n", fl, ln)
        self.assertIsNone(again())
        quiet(W.save_flags, self.D, self.boot, self.at(hours=5), fl)
        self.save(self.listed(3, 0), self.listed(4, 100), self.listed(13, 50, club="Spurs"))
        self.assertIsNone(again())                                                             # not finished yet
        W.save(ln / "started.json", {"17": {"1": [104, 105]}})                                 # Spurs played twice, so they aren't scored
        self.assertEqual(again(), [[0, .75, .8, 0], [1, 1, .75, 1]])
        text = (self.dir / "n" / "report.md").read_text()
        self.assertIn("differed from FPL (1 of about 100 needed)\n\n1 players, 0% of them started", text)
        self.assertIn("| Touchline Wire | 0% | 0.000 |", text); self.assertIn("| FPL | 75% | 0.562 |", text); self.assertIn("https://touchlinewire.com", text)


if __name__ == "__main__":
    unittest.main()
