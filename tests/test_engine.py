"""Quick checks of the engine's rules on small made-up inputs. Run: python tests/test_engine.py"""
import contextlib
import datetime as dt
import io
import json
import math
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import fpl_engine as E  # noqa: E402

NOW = pd.Timestamp("2026-12-23T12:00Z")


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        r = fn(*a, **k)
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

    def test_last_seasons_odds_are_added_and_nothing_else_changes(self):
        prev = league(last=10)
        odds = {"AvgCH": 1.9, "AvgCD": 3.6, "AvgCA": 4.2, "AvgC>2.5": 1.8, "AvgC<2.5": 2.1}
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
        line, out_ = E.news_line("Giles", "i", "Calf injury - Expected back 26 Dec", [17], back=True)
        self.assertTrue(not out_ and "should be back in time" in line, line)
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


if __name__ == "__main__":
    unittest.main()
