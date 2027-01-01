#!/usr/bin/env python3
"""
FPL Lab engine, version 2.

  python engine/fpl_engine.py                 # fresh data, writes site/data.json
  python engine/fpl_engine.py --cache .cache  # keep downloaded files between runs

Data
  Match, player and shot-level data come from FPL Core Insights
  (github.com/olbauday/FPL-Core-Insights), which merges the official FPL API
  with detailed match stats and refreshes at 07:30 and 17:30 UTC. If the
  official FPL API is reachable, prices, ownership and injury news are then
  overwritten with its live values, so team news is as fresh as possible.

Model, in short
  1. Team ratings: recency-weighted expected goals for and against (blended
     with real goals), adjusted for the opponents faced.
  2. Situational profiles: every shot is tagged by zone (six-yard box,
     central box, wide box, outside the box), body part and situation (open
     play, fast break, set piece). Each team gets a "concedes" and "creates"
     profile per category versus the league average.
  3. Player model: share of team xG and xA, expected minutes, DEFCON hit
     rate, bonus rate, saves, cards.
  4. Style matchup: a player's shot profile is crossed with the opponent's
     concession profile, nudging his expected goals up or down (capped).
  5. Points: Poisson-based expected points per fixture, plus plain-English
     explanations of the main drivers.
  6. Accuracy: the model is re-run as it would have been before each past
     gameweek and scored against actual points and against FPL's own
     expected points.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import hashlib
import http.client
import json
import sys
import math
import re
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

import minutes_check

SEASON = "2026-2027"
CORE = "https://raw.githubusercontent.com/olbauday/FPL-Core-Insights/main/data/{season}"
TOURNAMENT = "By%20Tournament/Premier%20League"
API = "https://fantasy.premierleague.com/api"

# ---------------------------------------------------------------- scoring
GOAL = {1: 10, 2: 6, 3: 5, 4: 4}
ASSIST = 3
CLEAN_SHEET = {1: 4, 2: 4, 3: 1, 4: 0}
DEFCON_POINTS = 2
DEFCON_THRESHOLD = {2: 10, 3: 12, 4: 12}

# ---------------------------------------------------------------- tuning
HORIZON = 6               # gameweeks shown in most views
BOOK_WEIGHT = 0.6         # share of a fixture's expected goals taken from bookmaker odds when available
ODDS_API = "https://api.the-odds-api.com/v4/sports/soccer_epl/odds"
TEAM_ALIASES = {   # bookmaker spellings -> FPL names
    "man united": "Man Utd", "manchester united": "Man Utd", "manchester utd": "Man Utd",
    "manchester city": "Man City", "tottenham": "Spurs", "tottenham hotspur": "Spurs",
    "nottingham forest": "Nott'm Forest", "nottm forest": "Nott'm Forest", "newcastle united": "Newcastle",
    "brighton and hove albion": "Brighton", "brighton hove albion": "Brighton", "wolverhampton wanderers": "Wolves",
    "west ham united": "West Ham", "leeds united": "Leeds", "ipswich": "Ipswich Town", "hull": "Hull City",
    "coventry": "Coventry City", "afc bournemouth": "Bournemouth", "leicester city": "Leicester",
    "sheffield utd": "Sheffield Utd", "sheffield united": "Sheffield Utd", "luton town": "Luton",
}
DECAY = 0.92                 # recency weight for player rates
TEAM_DECAY = 0.95            # recency weight for team ratings (0.95 predicted goals best; heavier recency did worse)
# What players projected 2+ actually scored as a share of the projection, for the coming week and each of the five after
# it (both seasons' re-runs pooled). Later weeks fall short because everyone is projected as if fit. Information only.
LATER_SHARE = [1.01, 0.95, 0.92, 0.89, 0.88, 0.86]
HAUL_TEST = dict(n=1516, fpl_proj=5.77, ours=3.81, actual=3.55, best_w=0.0)   # players with a 10+ score in their last three
BREAKOUT_TEST = dict(n=123, beat_again=0.38, avg_next=-0.07, threshold=0.4)   # surprise runs: two games well above forecast
# Availability over time: how much less often a player who's in the team today is still playing 60+ minutes
# each week further ahead (2025/26, expected starters, share playing 60+ minutes by week ahead; nailed players
# declined at the same rate). Applied to weeks two onwards only; next week is unchanged.
AVAIL_DECAY = {1: 0.03, 2: 0.04, 3: 0.045, 4: 0.035}
# Switched off (owner's decision, November 2026): future weeks are projected as if the player is fit, and news
# changes them when it arrives. The decay made later weeks look worse than nearer ones, which skewed chip timing
# and when-to-transfer decisions; for comparing players over the same weeks it changed little.
USE_AVAIL_DECAY = False
AVAIL_FLOOR = 0.78
FUTURE_TEST = dict(windows=540, seasons="2025/26 and 2026/27", mae_model=0.287, mae_last4=0.386, mae_season=0.300,
                   rise_hit=0.89, rise_n=93, rise_avg=0.46, fall_hit=0.87, fall_n=94, fall_avg=-0.51,
                   big_rise_hit=1.0, big_rise_n=17, hot_change=-0.43, hot_stayed=0.48, hot_n=123,
                   cold_change=0.50, cold_stayed=0.41, cold_n=69, box_signal=0.028)   # next-4 team xG forecasts, tested
FORM_TEST = dict(matches=370, loglik={"no extra form": -1.4489, "25% form": -1.4506, "50% form": -1.4537, "100% form": -1.4629},
                 decay={"0.80": -1.4527, "0.88": -1.4500, "0.92": -1.4489, "0.95": -1.4484}, verdict="no extra form; team decay 0.95")
TEAM_PRIOR_MATCHES = 4        # team styles, and team ratings when there's no last season to start from
# Where each club starts the season: last season's rating with every game counting the same, pulled towards average;
# promoted clubs get what promoted clubs have averaged (18 of them, 2021/22 to 2026/27). It counts as TEAM_START_MATCHES games.
# Logs: [level, last season's rating, promoted]. Three seasons, each scored with settings from the others: goals predicted
# better (log-likelihood +0.0043 a team and match, se 0.0014), points' squared error -0.006 (se 0.003), better in all three.
USE_TEAM_START = True         # False puts back the starting ratings used up to model 2026.12-d
TEAM_START = dict(att=(0.010, 0.657, -0.322), dfn=(-0.016, 0.543, 0.251))
TEAM_START_MATCHES = 8
FORM_N = 4                   # recent-form window, in matches
FORM_PRIOR_MATCHES = 2       # shrinks a team's recent-form ratio towards its overall rating
FORM_W_ATT = 0.0             # how much recent attacking form moves expected goals (set by form_test)
FORM_W_DEF = 0.0             # how much recent defensive form moves expected goals against
PEN_PRIOR_MATCHES = 8        # shrinks each team's penalty rate towards the league average
VENUE_PRIOR_MATCHES = 8      # shrinkage for each team's home/away split (shown as context)
VENUE_IN_MODEL = False       # team-specific splits made predictions worse when tested (see VENUE_TEST)
VENUE_TEST = dict(matches=369, seasons="2025/26 and 2026/27 to GW9",
                  loglik={"off": -1.4495, "light (32)": -1.4500, "medium (8)": -1.4537, "strong (2)": -1.4670},
                  verdict="off")   # average log-likelihood of actual goals per team-match; higher is better
GOAL_BLEND = 0.25
# Key players (v6.61, tested and switched OFF). A team's xG for and against with and without each of its most
# important players (60+ minutes against under 30), shrunk towards "no difference" by games in each group
# (KEY_PLAYER_K) and capped. In each fixture the effect is weighted by the chance he plays, so a fit regular counts
# as "with him" and an injured one as "without him". It improved this season's goal predictions but made last
# season's worse at every setting, and points slightly worse on both: see KEY_PLAYER_TEST. The projections never
# used the with/without gap before either; only the explanation text did, and that now checks whether he's fit.
USE_KEY_PLAYERS = False
# Returning regulars (v6.61, see returning_rivals): a player whose place is threatened by a fit regular coming back
# from injury has his chance of 60+ minutes multiplied by this (the lost share goes half to 1-59 minutes). Tested on
# the same rows: 0.93 improved MAE and RMSE in both seasons (this 2.0114 -> 2.0068 / 2.8189 -> 2.8184, last 1.9644 ->
# 1.9625 / 2.7986 -> 2.7985); 0.85 made last season's RMSE worse. Flagged players played 60+ 67% of the time against
# 75% predicted this season (226 cases), 73% against 75% last season (357): most of the signal is this season's.
RETURN_P60_MULT = 0.93
RETURN_TEST = dict(m100=dict(this=[2.0114, 2.8189], last=[1.9644, 2.7986]), m93=dict(this=[2.0068, 2.8184], last=[1.9625, 2.7985]),
                   m85=dict(this=[2.0019, 2.8186], last=[1.9606, 2.7987]))
KEY_PLAYER_K = 8          # games' worth of shrinkage towards no effect
KEY_PLAYER_CAP = 0.15     # at most 15% either way
KEY_PLAYER_MODE = "all"   # "all": his chance of playing (fitness x start chance); "out": only injury/suspension flags
KEY_PLAYER_TEST = dict(   # same player rows as the baseline; goals = mean Poisson log-likelihood per team-match
    base=dict(this=dict(mae=2.0114, rmse=2.8189, goals=-1.4799), last=dict(mae=1.9644, rmse=2.7986, goals=-1.4417)),
    k4=dict(this=dict(mae=2.0121, rmse=2.8189, goals=-1.4774), last=dict(mae=1.9659, rmse=2.7994, goals=-1.4448)),
    k8=dict(this=dict(mae=2.0120, rmse=2.8191, goals=-1.4771), last=dict(mae=1.9657, rmse=2.7993, goals=-1.4441)),
    k16=dict(this=dict(mae=2.0119, rmse=2.8191, goals=-1.4770), last=dict(mae=1.9651, rmse=2.7989, goals=-1.4431)),
    k8_cap25=dict(this=dict(mae=2.0125, rmse=2.8195, goals=-1.4756), last=dict(mae=1.9657, rmse=2.7994, goals=-1.4442)),
    out_only=dict(this=dict(mae=2.0122, rmse=2.8195, goals=-1.4780), last=dict(mae=1.9654, rmse=2.7992, goals=-1.4419)))
SHARE_PRIOR = {"g": {1: 0.0, 2: 0.04, 3: 0.10, 4: 0.22}, "a": {1: 0.005, 2: 0.06, 3: 0.12, 4: 0.10}}
SHARE_PRIOR_WEIGHT = 5.0
# Calmer goal and bonus rates (25 Dec 2026): a few big games moved both too much. NAME_NOT_LAST: fitted without 2025/26.
# Goals: his share of the team's xG gives more weight to where he started (last season, or his position), and 40% of the
# evidence is his shots and box touches at what they usually bring for his position, which settle down sooner than xG.
# Bonus: mostly his starting point, 60% of which comes from the goal and assist threat above; recent bonus counts for less.
CALM_GOALS = CALM_BONUS = True
GOAL_PRIOR_WEIGHT = 8.0
GOAL_EVIDENCE = {"shots": 0.2, "box": 0.2}                          # the rest is xG
XG_PER = {"shots": {2: 0.0905, 3: 0.0961, 4: 0.1493}, "box": {2: 0.0380, 3: 0.0494, 4: 0.0774}}       # xG a shot and a box touch usually bring
XG_PER_NOT_LAST = {"shots": {2: 0.0859, 3: 0.0966, 4: 0.1500}, "box": {2: 0.0378, 3: 0.0493, 4: 0.0787}}
BONUS_PRIOR_MINS, BONUS_SHARE_PART = 2500, 0.6
# per 90: always, per share of the team's xG, per share of its xA
BONUS_FROM_SHARES = {1: (0.216, 0.0, 0.0), 2: (0.125, 1.283, 0.689), 3: (-0.064, 2.134, 1.673), 4: (0.098, 1.788, 1.723)}
BONUS_FROM_SHARES_NOT_LAST = {1: (0.224, 0.0, 0.0), 2: (0.106, 1.070, 1.038), 3: (-0.125, 2.659, 1.600), 4: (0.352, 1.127, 1.754)}
# The dearest players (30 Dec 2026): calming suits players whose best games are mostly luck, but FPL prices a player at 12m or
# more because he really is that far above the rest, and his shots are better chances than usual for his position. So from
# this starting price the calmer rates start to give way to his own record (goals 5 matches' pull and xG only, bonus 450
# minutes' pull, as before the calming), and at the second price he's judged on it alone. None switches it off.
OWN_RECORD_PRICE = (10.0, 12.0)
DEFCON_PRIOR = {1: 0.0, 2: 0.30, 3: 0.15, 4: 0.05}
# The chance of the 2 DEFCON points, from how many defensive actions a player makes rather than how often he has reached
# the bar: nine actions in every match says more than "0 of 6". His actions per 90 (recent games count more, each game
# scaled by how much defending that opponent makes teams do) are pulled towards last season's rate and his position's, then
# scaled for this opponent, the goals expected against and the venue. A negative binomial gives the chance of 10 (or 12).
# DEFCON_TEST has the evidence. False goes back to the old estimate (share of full matches over the bar).
# As of every deadline from GW4, settings fitted on the other seasons only, standard errors from resampling gameweeks.
# brier: change in the squared error of the chance, players with 60+ minutes; points: change in squared error of the DEFCON
# points on the rows we score; total: change in RMSE of all points. Lower is better for all three.
DEFCON_TEST = {
    "2024/25": dict(brier=(-0.0031, 0.0007), points=(-0.0049, 0.0015), weeks_better="24 of 35", total=(-0.0019, 0.0013)),
    "2025/26": dict(brier=(-0.0044, 0.0008), points=(-0.0052, 0.0015), weeks_better="26 of 35", total=(0.0004, 0.0011)),
    "2026/27": dict(brier=(-0.0027, 0.0010), points=(-0.0042, 0.0017), weeks_better="10 of 13", total=(-0.0019, 0.0013)),
    "note": "Better on the DEFCON points in every season (defenders most, forwards no real change). Too small a part of a player's "
            "score to show in total points: -0.0009 RMSE (se 0.0007) over all 83 gameweeks, MAE unchanged, and -0.0015 (se 0.0007) for weeks 2 to 6. 2024/25 is scored as if the rule existed."}
USE_DEFCON_COUNTS = True
# rate: a typical player's actions per 90; spread: how much one match varies (higher = steadier); recent: weight kept
# per gameweek; own, last: 90s' worth of pull towards last season's rate, and of last season's towards the position's;
# opp: how far the opponent's figure counts; goals: per goal expected against above 1.35; home: home against away.
# Fitted on 2024/25, 2025/26 and 2026/27 to GW16, 15,331 player-matches of 60+ minutes. 2024/25 had no DEFCON points, only
# the action counts, which run 8% lower than since: the fit allows for that.
DEFCON_FIT = dict(rate={2: 7.87, 3: 8.15, 4: 4.86}, spread=15.8, recent=0.979, own=2.79, last=6.51, opp=0.380, goals=0.049, home=-0.059)
# The same without 2025/26, so that last season's re-run is scored on settings that never saw it
DEFCON_FIT_NOT_LAST = dict(rate={2: 7.56, 3: 7.97, 4: 4.72}, spread=19.5, recent=0.983, own=2.70, last=8.60, opp=0.330, goals=0.066, home=-0.058)
DEFCON_MINUTES = {2: 0.97, 3: 0.92, 4: 0.91}      # share of 90 minutes played by those who play 60 or more
BONUS_PRIOR = {1: 0.20, 2: 0.20, 3: 0.25, 4: 0.30}
MINUTE_WEIGHTS = [1.0, 0.8, 0.64, 0.51, 0.41]
PROFILE_PRIOR_XG = 1.0      # xG of league-average style mixed into each player profile
STYLE_WEIGHT = 0.5          # how much of the raw style matchup is applied
STYLE_CAP = (0.85, 1.15)
MIN_MINS_FOR_RANKS = 360

SIM_N = 3000               # simulated gameweeks per player for haul chance and ranges
OTHER_COMPS = ["Champions%20League", "Europa%20League", "Conference%20League", "EFL%20Cup", "FA%20Cup"]
CONGESTED_BEFORE = pd.Timedelta(4, unit="D")   # a cup or European match this close before a league game
CONGESTED_AFTER = pd.Timedelta(3, unit="D")    # ...or this close after it

POSITION = {"Goalkeeper": 1, "Defender": 2, "Midfielder": 3, "Forward": 4, "GKP": 1, "DEF": 2, "MID": 3, "FWD": 4}
POS_NAME = {1: "goalkeepers", 2: "defenders", 3: "midfielders", 4: "forwards"}

# Shot categories. x is distance from the goal line (pitch units), y is 0-100 across.
CATS = {
    "six": "the six-yard box", "central": "central areas of the box", "wide": "wide areas of the box",
    "outside": "outside the box", "head": "headers", "fast": "fast breaks", "setpiece": "set pieces",
}
CAT_SHORT = {"six": "Six-yard box", "central": "Central box", "wide": "Wide box", "outside": "Outside box",
             "head": "Headers", "fast": "Fast breaks", "setpiece": "Set pieces"}
ZONES = ["six", "central", "wide", "outside"]
SET_PIECES = {"corner", "set-piece", "throw-in-set-piece", "free-kick"}


def zone_of(x, y):
    central = 36.5 <= y <= 63.5
    if x <= 6 and central:
        return "six"
    if x <= 17:
        return "central" if central else "wide"
    return "outside"


# =========================================================== data loading
class DataUnavailable(RuntimeError):
    """A data file exists (or may exist) but couldn't be downloaded. Stops the run, so a gameweek can't quietly vanish."""


READ_PAUSES = (3, 10, 25)      # seconds to wait before each retry


def _fetch_csv(url):
    import io
    import urllib.request
    with urllib.request.urlopen(url, timeout=60) as r:
        return pd.read_csv(io.BytesIO(r.read()))


def _read(url: str, cache: Path | None, max_age: float | None = 6 * 3600) -> pd.DataFrame:
    """One CSV file. Only a 404 means the file isn't there (an empty table); any other failure is retried and then
    stops the run. Until December 2026 every network error counted as "not there", so a failed download could remove
    a gameweek without a word."""
    path = None
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
        path = cache / (hashlib.md5(url.encode()).hexdigest() + ".csv")
        if path.exists() and (max_age is None or time.time() - path.stat().st_mtime < max_age):
            try:
                return pd.read_csv(path)
            except pd.errors.EmptyDataError:
                return pd.DataFrame()
    df, err = None, None
    for wait in (0, *READ_PAUSES):
        if wait:
            print(f"Retrying in {wait}s: {url} ({err})")
            time.sleep(wait)
        try:
            df = _fetch_csv(url)
            break
        except pd.errors.EmptyDataError:
            df = pd.DataFrame()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                df = pd.DataFrame()
                break
            err = f"HTTP {e.code}"
        except (OSError, http.client.HTTPException, pd.errors.ParserError, UnicodeDecodeError) as e:   # timeouts, dropped or cut-off downloads
            err = f"{type(e).__name__}: {e}"[:160]
    if df is None:
        raise DataUnavailable(f"{url} could not be downloaded after {len(READ_PAUSES) + 1} tries ({err})")
    if path is not None:
        df.to_csv(path, index=False)
    return df


def _bool(s):
    return s.astype(str).str.lower().isin(["true", "1", "1.0"])


def load_core(season: str = SEASON, cache: Path | None = None, cups: bool = True):
    base = CORE.format(season=season)
    age = None if season != SEASON else 6 * 3600          # finished seasons never change
    rd = lambda url: _read(url, cache, age)
    teams = rd(f"{base}/teams.csv")
    roster = rd(f"{base}/players.csv")
    snaps = rd(f"{base}/playerstats.csv")

    matches, pgs, pms, shots = [], [], [], []
    for gw in range(1, 39):
        folder = f"{base}/{TOURNAMENT}/GW{gw}"
        m = rd(f"{folder}/matches.csv")
        if m.empty:
            continue
        m["gameweek"] = gw
        matches.append(m)
        if _bool(m["finished"]).any():
            for name, bucket in (("player_gameweek_stats", pgs), ("playermatchstats", pms), ("shots", shots)):
                d = rd(f"{folder}/{name}.csv")
                if not d.empty:
                    d["gw"] = gw
                    bucket.append(d)

    code2id = dict(zip(teams["code"].astype(int), teams["id"].astype(int)))
    m = pd.concat(matches, ignore_index=True)
    fixtures = pd.DataFrame({
        "id": m["match_id"].astype(str), "event": m["gameweek"].astype(int),
        "team_h": m["home_team"].map(lambda c: code2id.get(int(c)) if pd.notna(c) else None),
        "team_a": m["away_team"].map(lambda c: code2id.get(int(c)) if pd.notna(c) else None),
        "kickoff": pd.to_datetime(m["kickoff_time"], utc=True, errors="coerce"),
        "finished": _bool(m["finished"]),
        "hs": pd.to_numeric(m["home_score"], errors="coerce"), "as": pd.to_numeric(m["away_score"], errors="coerce"),
        "xg_h": pd.to_numeric(m["home_expected_goals_xg"], errors="coerce"),
        "xg_a": pd.to_numeric(m["away_expected_goals_xg"], errors="coerce"),
    }).dropna(subset=["team_h", "team_a"]).drop_duplicates("id")
    fixtures[["team_h", "team_a"]] = fixtures[["team_h", "team_a"]].astype(int)

    # current players: roster plus the latest snapshot of FPL fields
    snaps = snaps.copy()
    snaps["gw"] = pd.to_numeric(snaps["gw"], errors="coerce")
    latest = snaps.sort_values("gw").groupby("id").tail(1)
    players = roster.rename(columns={"player_id": "id"}).merge(
        latest.drop(columns=[c for c in ("first_name", "second_name", "web_name") if c in latest.columns]),
        on="id", how="left")
    players["team"] = players["team_code"].map(code2id)
    players["element_type"] = players["position"].map(POSITION)
    players = players.dropna(subset=["team", "element_type"])
    players[["team", "element_type"]] = players[["team", "element_type"]].astype(int)

    pg = pd.concat(pgs, ignore_index=True) if pgs else pd.DataFrame()
    pm = pd.concat(pms, ignore_index=True) if pms else pd.DataFrame()
    sh = pd.concat(shots, ignore_index=True) if shots else pd.DataFrame()
    before = rd(f"{CORE.format(season=PREV_SEASON)}/players.csv") if season == SEASON else pd.DataFrame()
    was = dict(zip(before["player_code"], before["team_code"].map(code2id))) if {"player_code", "team_code"} <= set(before.columns) else {}
    was = {i: int(was[c]) for i, c in zip(players["id"], players["player_code"]) if pd.notna(was.get(c))} if "player_code" in players else {}
    hist = build_history(pg, pm, players, fixtures, match_clubs(pm, sh, players, fixtures, was))
    shots_df = attribute_shots(build_shots(sh, fixtures), hist)
    if cups:
        cups, cup_mins = load_cups(base, cache, code2id)
    else:
        cups = pd.DataFrame(columns=["match", "comp", "team", "kickoff", "finished"])
        cup_mins = pd.DataFrame(columns=["player", "match", "comp", "kickoff", "minutes"])
    return SimpleNamespace(players=players, teams=teams, fixtures=fixtures, hist=hist, shots=shots_df,
                           snaps=snaps, cups=cups, cup_mins=cup_mins, source="FPL Core Insights", season=season,
                           code2id=code2id, team_prior={}, player_prior={})


def load_cups(base, cache, code2id):
    """Every cup and European match involving a Premier League side, plus player minutes in them."""
    rows, mins = [], []
    for comp in OTHER_COMPS:
        name = comp.replace("%20", " ")
        for gw in range(1, 39):
            folder = f"{base}/By%20Tournament/{comp}/GW{gw}"
            m = _read(f"{folder}/matches.csv", cache)
            if m.empty:
                continue
            fin = _bool(m["finished"])
            for side in ("home_team", "away_team"):
                for r, f in zip(m.itertuples(), fin):
                    code = getattr(r, side)
                    if pd.notna(code) and int(code) in code2id:
                        home = side == "home_team"
                        rows.append(dict(match=str(r.match_id), comp=name, team=code2id[int(code)],
                                         kickoff=pd.to_datetime(r.kickoff_time, utc=True, errors="coerce"), finished=bool(f),
                                         home=home, opp=opponent(r, not home, name, code2id)))
            if fin.any():
                pm = _read(f"{folder}/playermatchstats.csv", cache)
                if not pm.empty:
                    pm = pm[["player_id", "match_id", "minutes_played"]].copy()
                    pm["match"] = pm["match_id"].astype(str)
                    mins.append(pm)
    cups = pd.DataFrame(rows, columns=["match", "comp", "team", "kickoff", "finished", "home", "opp"]).drop_duplicates(["match", "team"])
    cm = pd.concat(mins, ignore_index=True) if mins else pd.DataFrame(columns=["player_id", "match", "minutes_played"])
    ko = cups.drop_duplicates("match").set_index("match")["kickoff"]
    cm = cm.assign(kickoff=cm["match"].map(ko), minutes=pd.to_numeric(cm["minutes_played"], errors="coerce").fillna(0),
                   player=pd.to_numeric(cm["player_id"], errors="coerce"), comp=cm["match"].map(
                       cups.drop_duplicates("match").set_index("match")["comp"]))
    return cups, cm[["player", "match", "comp", "kickoff", "minutes"]]


# Short names for clubs outside the league, where the match file's own wording is long or loses its accents
CLUB_NAMES = {"paris-saint-germain": "PSG", "borussia-dortmund": "Dortmund", "sporting-cp": "Sporting", "real-betis": "Betis",
              "rb-leipzig": "Leipzig", "wolverhampton-wanderers": "Wolves", "blackburn-rovers": "Blackburn", "slavia-prague": "Slavia Prague",
              "hapoel-beer-sheva": "Hapoel Be’er Sheva", "west-ham-united": "West Ham", "west-bromwich-albion": "West Brom",
              "queens-park-rangers": "QPR", "sheffield-united": "Sheffield Utd", "sheffield-wednesday": "Sheffield Wed", "milton-keynes-dons": "MK Dons"}


def club_label(slug):
    """'fc-porto' -> 'Porto', 'bradford-city' -> 'Bradford City'."""
    if slug in CLUB_NAMES:
        return CLUB_NAMES[slug]
    s = re.sub(r"-(fc|afc|fk|sk|bk)$", "", re.sub(r"^(fc|afc|fk|sk)-", "", slug))
    return CLUB_NAMES.get(s) or " ".join(w[:1].upper() + w[1:] for w in s.split("-") if w)


def opponent(r, home, comp, code2id):
    """The home (or away) side of one row of a match file: our club number for a league club, otherwise a name taken
    from the match's address, e.g. 26-27-fa-cup-bradford-city-vs-arsenal-2027-01-08. None if it can't be read."""
    code = pd.to_numeric(getattr(r, "home_team" if home else "away_team", None), errors="coerce")
    if pd.notna(code) and int(code) in code2id:
        return code2id[int(code)]
    m = re.fullmatch(r"\d\d-\d\d-" + re.escape(comp.lower().replace(" ", "-")) + r"-(.+)-vs-(.+?)(?:-\d{4}-\d\d-\d\d)?", str(r.match_id))
    return club_label(m[1 if home else 2]) if m else None


CALENDAR_COMPS = {"Champions League": "UCL", "Europa League": "UEL", "Conference League": "UECL", "EFL Cup": "EFL", "FA Cup": "FA"}
CALENDAR_BACK = 8            # days before now, so the rest before each club's next match can be counted


def calendar_export(ds, now):
    """For the Calendar page: every league, cup and European match of the 20 clubs, from a few days ago to the end of what
    the source lists, in order of kick-off: {ko, c, h, a} plus gw for a league match. h and a are club numbers, or a name for a
    club outside the league; ko is UTC. `cups_to` is the last cup or European match listed: later rounds aren't drawn yet, so
    a clear diary after it means nothing. None if it can't be made."""
    try:
        since, rows = now - pd.Timedelta(CALENDAR_BACK, unit="D"), {}
        z = lambda t: t.strftime("%Y-%m-%dT%H:%MZ")
        for r in ds.fixtures.itertuples():
            if pd.notna(r.kickoff) and r.kickoff >= since:
                rows[("PL", int(r.team_h), int(r.team_a), z(r.kickoff))] = dict(ko=z(r.kickoff), c="PL", h=int(r.team_h), a=int(r.team_a), gw=int(r.event))
        last = None
        for r in ds.cups.itertuples():
            comp, opp = CALENDAR_COMPS.get(r.comp), getattr(r, "opp", None)
            if comp is None or pd.isna(r.kickoff) or r.kickoff < since:
                continue
            opp = opp if isinstance(opp, str) else int(opp) if pd.notna(opp) else "To be decided"
            h, a = (int(r.team), opp) if r.home else (opp, int(r.team))
            rows[(comp, h, a, z(r.kickoff))] = dict(ko=z(r.kickoff), c=comp, h=h, a=a)       # both clubs in the league: the same match twice
            last = max(last or r.kickoff, r.kickoff)
        return dict(cups_to=z(last) if last is not None else None, matches=sorted(rows.values(), key=lambda m: (m["ko"], m["c"], str(m["h"]))))
    except Exception as e:  # noqa: BLE001 - a calendar must never stop a run
        print("Calendar not made:", e)
        return None


def match_clubs(pm, sh, players, fixtures, was=None):
    """Which club each player played for in each past match, for anyone who has moved between Premier League clubs.
    The match file names the match but not the side, so: his clubs over the season are the shortest run of moves that
    fits every match he was in and ends at his club today. Where that leaves two answers (one match before a move, or
    a match between his old and new clubs), the side his shots were recorded for decides, then the goals his team let in,
    then his club last season (was: {player: club}). If it's still a toss-up, the match is left as it was before.
    {(player, gameweek): club}, only where it isn't his current club."""
    if pm.empty or fixtures.empty:
        return {}
    fx = fixtures.assign(id=fixtures["id"].astype(str)).drop_duplicates("id").set_index("id")
    now = dict(zip(players["id"], players["team"]))
    pm = pm.assign(m=pm["match_id"].astype(str), p=pd.to_numeric(pm["player_id"], errors="coerce"))
    pm = pm[pm["m"].isin(fx.index) & pm["p"].isin(now)]
    pm = pm.assign(h=pm["m"].map(fx["team_h"]), a=pm["m"].map(fx["team_a"]), ko=pm["m"].map(fx["kickoff"]), ev=pm["m"].map(fx["event"]), t=pm["p"].map(now))
    movers = set(pm.loc[(pm["t"] != pm["h"]) & (pm["t"] != pm["a"]), "p"])
    if not movers:
        return {}
    side = {}
    if len(sh) and {"player_id", "is_home", "match_id"} <= set(sh.columns):
        s = sh[pd.to_numeric(sh["player_id"], errors="coerce").isin(movers)]
        for m, p, home in zip(s["match_id"].astype(str), pd.to_numeric(s["player_id"]), _bool(s["is_home"])):
            side[(int(p), m)] = home
    for r in pm[pm["p"].isin(movers)].itertuples():       # a full match: the goals against him were the other side's score
        mins, ga = pd.to_numeric(getattr(r, "minutes_played", None), errors="coerce"), pd.to_numeric(getattr(r, "team_goals_conceded", None), errors="coerce")
        hs, as_ = fx.at[r.m, "hs"], fx.at[r.m, "as"]
        if (int(r.p), r.m) not in side and mins >= 90 and hs != as_ and ga in (hs, as_):
            side[(int(r.p), r.m)] = ga == as_
    out = {}
    for pid, g in pm[pm["p"].isin(movers)].sort_values("ko").groupby("p"):
        cur = int(g["t"].iloc[0])
        best = {cur: (0, [()])}            # club after this match -> (cost, every cheapest run of clubs from here on), going back in time
        for r in g.iloc[::-1].itertuples():
            step = {}
            for club, home in ((int(r.h), True), (int(r.a), False)):
                known = side.get((int(pid), r.m))
                extra = (60 if known is not None and known != home else 0) + (1 if club not in (cur, (was or {}).get(int(pid))) else 0)
                costs = {nxt: c + extra + 100 * (club != nxt) for nxt, (c, _) in best.items()}
                low = min(costs.values())
                step[club] = (low, [(club, *path) for nxt, c in costs.items() if c == low for path in best[nxt][1]][:50])
            best = step
        low = min(c for c, _ in best.values())
        runs = [p for c, ps in best.values() if c == low for p in ps]
        for i, r in enumerate(g.itertuples()):
            if len({p[i] for p in runs}) == 1 and runs[0][i] != cur:
                out[(int(pid), int(r.ev))] = runs[0][i]
    return out


def fix_defender_defcon(h, pos):
    """FPL counts a defender's defensive contributions as clearances, blocks, interceptions and tackles. In 2025/26 the
    source files also counted ball recoveries for GW2 to GW10 (811 rows, 269 of them wrongly reaching 10), so add the
    parts up ourselves. `pos`: each row's position. Returns the column to use."""
    if not {"clearances_blocks_interceptions", "tackles"} <= set(h.columns):
        return h["defensive_contribution"]
    parts = h[["clearances_blocks_interceptions", "tackles"]].apply(pd.to_numeric, errors="coerce")
    return h["defensive_contribution"].where((pos != 2) | parts.isna().any(axis=1), parts.sum(axis=1))


def points_check(h, pos):
    """Do each row's parts add up to FPL's points? Returns the gameweeks with rows that don't."""
    cols = ["minutes", "goals_scored", "assists", "clean_sheets", "goals_conceded", "saves", "yellow_cards", "red_cards", "bonus",
            "own_goals", "penalties_saved", "penalties_missed", "defensive_contribution", "event_points"]
    if not set(cols) <= set(h.columns):
        return {}
    v = h[cols].apply(pd.to_numeric, errors="coerce").fillna(0)
    m = v.minutes
    pts = ((m > 0).astype(int) + (m >= 60) + pos.map(GOAL) * v.goals_scored + ASSIST * v.assists + pos.map(CLEAN_SHEET) * v.clean_sheets
           - (pos <= 2) * (v.goals_conceded // 2) + (pos == 1) * (v.saves // 3) - v.yellow_cards - 3 * v.red_cards + v.bonus
           + DEFCON_POINTS * (v.defensive_contribution >= pos.map(DEFCON_THRESHOLD).fillna(999))
           - 2 * v.own_goals + 5 * v.penalties_saved - 2 * v.penalties_missed)
    return {int(g): int(n) for g, n in h.loc[pts != v.event_points, "gw"].value_counts().sort_index().items()}


MATCH_PARTS = ["app", "goals", "assists", "cs", "gc", "saves", "bonus", "defcon", "cards"]


def matches_export(ds):
    """site/matches.json: every player's matches this season and where the points came from, for the player page and the
    DEFCON page. Its own file, downloaded only when one of them is opened, so data.json doesn't grow.

    p[player id] = one row per gameweek his club played, oldest first: [gameweek, opponent, home, goals for, goals against,
    minutes, started, points, goals, assists, xG, xA, defensive actions, matches, parts...]. parts are the points from each
    of MATCH_PARTS in that order (cards also holds own goals and missed penalties, saves also holds penalty saves), with
    zeros at the end left off. In a double gameweek our source has one row for both matches: matches is 2, the opponent and
    score are the first one's, and the parts needn't add up to the points."""
    h = ds.hist
    if h is None or not len(h):
        return dict(season=ds.season, parts=MATCH_PARTS, p={})
    pos = h["element"].map(dict(zip(ds.players["id"], ds.players["element_type"])))
    n = lambda c: pd.to_numeric(h[c], errors="coerce").fillna(0) if c in h else pd.Series(0, index=h.index)
    m, dc = n("minutes"), n("defensive_contribution")
    parts = pd.DataFrame(dict(
        app=(m > 0).astype(int) + (m >= 60).astype(int), goals=pos.map(GOAL) * n("goals_scored"), assists=ASSIST * n("assists"),
        cs=pos.map(CLEAN_SHEET) * n("clean_sheets"), gc=-1 * (pos <= 2).astype(int) * (n("goals_conceded") // 2),
        saves=(pos == 1).astype(int) * (n("saves") // 3) + 5 * n("penalties_saved"), bonus=n("bonus"),
        defcon=DEFCON_POINTS * (dc >= pos.map(DEFCON_THRESHOLD).fillna(999)).astype(int),
        cards=-n("yellow_cards") - 3 * n("red_cards") - 2 * n("own_goals") - 2 * n("penalties_missed")))[MATCH_PARTS].fillna(0).astype(int).to_numpy()
    fx, done = ds.fixtures, ds.fixtures[ds.fixtures["finished"]]
    score = dict(zip(fx["id"], zip(fx["hs"], fx["as"])))
    games = pd.concat([done["event"] * 100 + done["team_h"], done["event"] * 100 + done["team_a"]]).value_counts().to_dict()
    whole = lambda v: None if pd.isna(v) else int(v)
    t = pd.DataFrame(dict(id=h["element"].astype(int), gw=h["event"].astype(int), opp=h["opp"].astype(int), home=h["was_home"].astype(bool), fixture=h["fixture"],
                          team=h["team"].astype(int), mins=m.astype(int), st=n("starts").astype(int), pts=n("event_points").astype(int), g=n("goals_scored").astype(int),
                          a=n("assists").astype(int), xg=n("xg").round(2), xa=n("xa").round(2), dc=dc.astype(int), i=range(len(h))))
    t = t[t["id"].isin(set(t.loc[t["mins"] > 0, "id"]))]    # leave out anyone who hasn't played
    out = {}
    for r in t.sort_values("gw", kind="stable").itertuples():
        hs, as_ = score.get(r.fixture, (None, None))
        row = [r.gw, r.opp, int(r.home), whole(hs if r.home else as_), whole(as_ if r.home else hs), r.mins, r.st, r.pts, r.g, r.a,
               round(float(r.xg), 2), round(float(r.xa), 2), r.dc, int(games.get(r.gw * 100 + r.team, 1))] + [int(v) for v in parts[r.i]]
        while len(row) > 14 and row[-1] == 0:
            row.pop()
        out.setdefault(r.id, []).append(row)
    return dict(season=ds.season, parts=MATCH_PARTS, p=out)


def safe_matches(ds):
    """An extra: a fault here must never stop the numbers from being published."""
    try:
        return matches_export(ds)
    except Exception as e:
        print("::warning::matches.json not made:", e)
        return None


def build_history(pg, pm, players, fixtures, clubs=None):
    """One row per player per finished match, FPL scoring stats plus match detail."""
    if pg.empty:
        return pd.DataFrame()
    num = lambda df, cols: df.assign(**{c: pd.to_numeric(df[c], errors="coerce").fillna(0) for c in cols if c in df})
    pg = num(pg, ["minutes", "starts", "event_points", "goals_scored", "assists", "saves", "bonus", "yellow_cards",
                  "defensive_contribution", "expected_goals", "expected_assists", "clean_sheets"])
    team_of = dict(zip(players["id"], players["team"]))
    pg = pg.rename(columns={"id": "element"})
    pg["team"] = [(clubs or {}).get((e, g), team_of.get(e)) for e, g in zip(pg["element"], pg["gw"])]   # the club he played for then
    pg = pg.dropna(subset=["team"])
    pg["team"] = pg["team"].astype(int)
    pos = pg["element"].map(dict(zip(players["id"], players["element_type"])))
    pg["defensive_contribution"] = fix_defender_defcon(pg, pos)
    done = fixtures[fixtures["finished"]]
    games = pd.concat([done["event"] * 100 + done["team_h"], done["event"] * 100 + done["team_a"]]).value_counts()
    one = (pd.to_numeric(pg["gw"], errors="coerce") * 100 + pg["team"]).map(games) == 1   # the files hold one row for both matches of a double
    off = points_check(pg[one], pos[one])
    if off:
        print(f"Points that don't add up from their parts (rows by gameweek): {off}")

    slot = {}
    for r in done.sort_values("kickoff").itertuples():
        slot.setdefault((r.event, r.team_h), (r.id, r.team_a, True, r.kickoff))
        slot.setdefault((r.event, r.team_a), (r.id, r.team_h, False, r.kickoff))
    rows = []
    for r in pg.itertuples():
        s = slot.get((int(r.gw), r.team))
        if s:
            rows.append((r.Index, *s))
    link = pd.DataFrame(rows, columns=["i", "fixture", "opp", "was_home", "kickoff"]).set_index("i")
    h = pg.join(link, how="inner")
    h["event"] = h["gw"].astype(int)

    if not pm.empty:
        extra = ["xg", "xa", "touches_opposition_box", "total_shots", "aerial_duels_won", "accurate_crosses",
                 "chances_created", "xgot", "goals_prevented", "corners", "penalties_scored", "touches", "accurate_passes",
                 "final_third_passes"]
        for c in extra:
            if c not in pm.columns:
                pm[c] = np.nan
        pm = num(pm, extra)
        pm = pm.rename(columns={"player_id": "element", "match_id": "fixture"})[["element", "fixture"] + extra]
        pm["fixture"] = pm["fixture"].astype(str)
        h = h.merge(pm.drop_duplicates(["element", "fixture"]), on=["element", "fixture"], how="left")
    for c in ["xg", "xa", "touches_opposition_box", "total_shots", "aerial_duels_won", "accurate_crosses",
              "chances_created", "xgot", "goals_prevented", "corners", "penalties_scored", "touches", "accurate_passes",
              "final_third_passes"]:
        if c not in h:
            h[c] = np.nan
    h["xg"] = h["xg"].where(h["minutes"] > 0, 0).fillna(h["expected_goals"])
    h["xa"] = h["xa"].where(h["minutes"] > 0, 0).fillna(h["expected_assists"])
    h = h.fillna({"touches_opposition_box": 0, "total_shots": 0, "aerial_duels_won": 0, "accurate_crosses": 0,
                  "chances_created": 0, "xgot": 0, "goals_prevented": 0, "corners": 0, "penalties_scored": 0})
    return h.sort_values(["element", "kickoff"]).reset_index(drop=True)


def build_shots(sh, fixtures):
    if sh.empty:
        return pd.DataFrame(columns=["fixture", "event", "team", "opp", "player", "xg", "xgot", "zone", "head", "sit", "pen", "raw", "x", "y", "outcome"])
    f = fixtures.set_index("id")
    sh = sh[sh["match_id"].astype(str).isin(f.index)].copy()
    sh["fixture"] = sh["match_id"].astype(str)
    home = _bool(sh["is_home"])
    sh["team"] = np.where(home, sh["fixture"].map(f["team_h"]), sh["fixture"].map(f["team_a"]))
    sh["opp"] = np.where(home, sh["fixture"].map(f["team_a"]), sh["fixture"].map(f["team_h"]))
    sh["event"] = sh["fixture"].map(f["event"])
    sh["xg"] = pd.to_numeric(sh["xg"], errors="coerce").fillna(0)
    sh["zone"] = [zone_of(x, y) for x, y in zip(sh["start_x"].fillna(30), sh["start_y"].fillna(50))]
    sh["head"] = sh["body_part"].eq("head")
    sh["pen"] = sh["situation"].eq("penalty")
    sh["sit"] = np.where(sh["situation"].isin(SET_PIECES), "setpiece",
                         np.where(sh["situation"].eq("fast-break"), "fast", np.where(sh["pen"], "pen", "open")))
    sh["player"] = pd.to_numeric(sh["player_id"], errors="coerce")
    sh["raw"] = sh["situation"].astype(str)
    sh["xgot"] = pd.to_numeric(sh["xgot"], errors="coerce")
    sh["x"] = pd.to_numeric(sh.get("start_x"), errors="coerce")
    sh["y"] = pd.to_numeric(sh.get("start_y"), errors="coerce")
    sh["outcome"] = sh.get("outcome", pd.Series("", index=sh.index)).astype(str)
    return sh[["fixture", "event", "team", "opp", "player", "xg", "xgot", "zone", "head", "sit", "pen", "raw", "x", "y", "outcome"]].reset_index(drop=True)


def attribute_shots(sh, hist):
    """About one shot in ten arrives without a player id. Give each to the teammate in that
    match whose expected goals are not yet accounted for by his tagged shots."""
    miss = sh["player"].isna()
    if not miss.any() or hist.empty:
        return sh
    got = sh[~miss].groupby(["fixture", "player"])["xg"].sum().to_dict()
    resid = {}
    for r in hist[hist["minutes"] > 0].itertuples():
        resid.setdefault((r.fixture, r.team), {})[r.element] = r.xg - got.get((r.fixture, r.element), 0.0)
    sh = sh.copy()
    for i in sh.index[miss].to_series().sort_values(key=lambda idx: -sh.loc[idx, "xg"]):
        cands = resid.get((sh.at[i, "fixture"], sh.at[i, "team"]))
        if not cands:
            continue
        pid, rem = max(cands.items(), key=lambda kv: kv[1])
        xg = sh.at[i, "xg"]
        if rem >= 0.5 * xg - 0.02:
            sh.at[i, "player"] = pid
            cands[pid] = rem - xg
    return sh


# Switched off after testing (November 2026):
# - ClubElo: an Elo rating built from every result since August 2025 made this season's predictions slightly worse
#   (goals log-likelihood -1.4863 against -1.4822 on GW3-9, -1.3733 against -1.3705 on GW7-9); ClubElo is the same
#   kind of results-based rating, and the site was returning HTTP 502 to GitHub's servers anyway.
# - Understat: now answers its data address from GitHub's servers with an ordinary web page instead of data, and it
#   only ever fed the "second opinion" figures on player pages, never the projections.
USE_CLUBELO = False
USE_UNDERSTAT = False
SOURCE_NOTES = {}
SOURCE_STATE = {}           # extra sources that only report when they were actually tried           # why a data source wasn't used this run, shown on the Model tab


def note_source(name, why):
    SOURCE_NOTES[name] = str(why)[:160]
    print(f"{name}: {why}")


_FPL_SESSION = None


def fpl_session():
    """One shared HTTP session for the official FPL API: keeps connections open, identifies itself,
    and retries politely (with backoff) when FPL is busy or updating between gameweeks."""
    global _FPL_SESSION
    if _FPL_SESSION is None:
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry
        s = requests.Session()
        s.headers["User-Agent"] = "Mozilla/5.0 (FPL Lab)"
        retry = Retry(total=4, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
        s.mount("https://", HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=8))
        _FPL_SESSION = s
    return _FPL_SESSION


def overlay_api(ds):
    """Replace prices, ownership and injury news with live official values, if reachable."""
    try:
        import requests
        boot = fpl_session().get(f"{API}/bootstrap-static/", timeout=20,
                            headers={"User-Agent": "Mozilla/5.0 (FPL Lab)"}).json()
    except Exception as e:  # noqa: BLE001
        print("Official API not reachable, using dataset values:", e)
        return False
    live = pd.DataFrame(boot["elements"]).set_index("id")
    ds.managers = boot.get("total_players")          # turns transfer counts into a change in ownership (own_changes)
    try:   # is the match data behind the official game? (FPL Core Insights updates twice a day)
        fpl_done = max((e["id"] for e in boot.get("events", []) if e.get("finished") and e.get("data_checked")), default=0)
        core_done = int(ds.fixtures.loc[ds.fixtures["finished"], "event"].max())
        ds.behind = max(0, fpl_done - core_done)
        if ds.behind:
            print(f"Match data is {ds.behind} gameweek(s) behind the official game")
    except Exception:  # noqa: BLE001
        ds.behind = 0
    try:   # FPL's own calendar: deadlines, and which gameweek it says is next
        ds.deadlines = {int(e["id"]): pd.Timestamp(e["deadline_time"]) for e in boot.get("events", []) if e.get("deadline_time")}
        ds.fpl_next = next((int(e["id"]) for e in boot.get("events", []) if e.get("is_next")), None)
        ds.fpl_average = {int(e["id"]): int(e["average_entry_score"]) for e in boot.get("events", []) if e.get("finished") and e.get("average_entry_score")}
    except Exception as e:  # noqa: BLE001
        print("FPL's deadlines couldn't be read:", e)
        ds.deadlines, ds.fpl_next = {}, None
    p = ds.players.set_index("id")
    for col in ["status", "news", "news_added", "chance_of_playing_next_round", "selected_by_percent", "penalties_order",
                "corners_and_indirect_freekicks_order", "ep_next", "transfers_in_event", "transfers_out_event",
                "price_change_percent", "price_change_hourly_rate", "price_change_projections",
                "price_change_locked_until"]:
        if col in live:
            val = live[col]
            words = col in ("status", "news", "news_added")     # never numbers, even when our copy's column is empty (pandas calls that numeric)
            if col in p and pd.api.types.is_numeric_dtype(p[col]) and not words:
                val = pd.to_numeric(val, errors="coerce")   # API sends some numbers as text, e.g. "25.3"
            elif col in p:
                p[col] = p[col].astype(object)
            p.loc[p.index.intersection(live.index), col] = val
    p.loc[p.index.intersection(live.index), "now_cost"] = live["now_cost"] / 10
    if "code" in live:                                # his number on the Premier League's site, for his photo
        have = pd.to_numeric(p["player_code"], errors="coerce") if "player_code" in p else pd.Series(np.nan, index=p.index)
        p["player_code"] = have.fillna(live["code"])
    ds.players = p.reset_index()
    try:   # official fixture list: catches rearranged games (new doubles) and games awaiting a date (new blanks)
        import requests
        fx = fpl_session().get(f"{API}/fixtures/", timeout=20).json()
        pairs = {(r.team_h, r.team_a): r.Index for r in ds.fixtures.itertuples()}
        ds.unscheduled, added, lost = [], [], []
        for f in fx:
            idx = pairs.get((f["team_h"], f["team_a"]))
            if f.get("event") is None:
                ds.unscheduled.append(dict(h=int(f["team_h"]), a=int(f["team_a"])))
                if idx is not None:
                    ds.fixtures.loc[idx, "event"] = 99
            elif idx is None and (f.get("finished") or f.get("finished_provisional")):
                lost.append(f)          # played, but our match data doesn't have it: data_checks() stops the run
            elif idx is None:           # still to play and not in our match data (a rearranged game): take FPL's word
                added.append({"id": f"fpl-{f.get('id')}", "event": int(f["event"]), "team_h": int(f["team_h"]), "team_a": int(f["team_a"]),
                              "kickoff": pd.Timestamp(f["kickoff_time"]) if f.get("kickoff_time") else pd.NaT, "finished": False})
            else:
                ds.fixtures.loc[idx, "event"] = int(f["event"])
                if f.get("kickoff_time"):
                    ds.fixtures.loc[idx, "kickoff"] = pd.Timestamp(f["kickoff_time"])
        ds.fixtures = ds.fixtures[ds.fixtures["event"] != 99]
        if added:
            ds.fixtures = pd.concat([ds.fixtures, pd.DataFrame(added).reindex(columns=ds.fixtures.columns).astype(
                {"team_h": int, "team_a": int, "event": int, "finished": bool})], ignore_index=True)
            ds.fixtures["kickoff"] = pd.to_datetime(ds.fixtures["kickoff"], utc=True)     # a match without a kick-off time yet would turn the column into text
            print(f"{len(added)} coming matches weren't in the match data, taken from the official fixture list")
        if lost:
            print(f"{len(lost)} matches already played are missing from the match data")
        ds.fixtures_live = True
    except Exception as e:  # noqa: BLE001
        print("Official fixture list not reachable:", e)
    ds.source = "FPL Core Insights, with live prices and news from the official FPL API"
    ds.live_ok = True
    return True


def at_cutoff(ds, gw):
    """The dataset exactly as it looked after gameweek `gw` (for backtesting)."""
    fx = ds.fixtures.copy()
    fx["finished"] = fx["finished"] & (fx["event"] <= gw)
    snap = ds.snaps[ds.snaps["gw"] == gw]
    was = ds.snaps[ds.snaps["gw"] == gw - 1]
    own_before = dict(zip(was["id"], pd.to_numeric(was["selected_by_percent"], errors="coerce"))) if "selected_by_percent" in was else {}
    keep = ["id", "status", "news", "chance_of_playing_next_round", "now_cost", "selected_by_percent",
            "penalties_order", "corners_and_indirect_freekicks_order", "ep_next"]
    players = ds.players.drop(columns=[c for c in keep[1:] if c in ds.players]).merge(
        snap[[c for c in keep if c in snap]], on="id", how="inner")
    return SimpleNamespace(players=players, teams=ds.teams, fixtures=fx,
                           hist=ds.hist[ds.hist["event"] <= gw], shots=ds.shots[ds.shots["event"] <= gw],
                           snaps=ds.snaps, cups=ds.cups, cup_mins=ds.cup_mins, source=ds.source, season=ds.season,
                           code2id=ds.code2id, team_prior=ds.team_prior, player_prior=ds.player_prior, own_before=own_before,
                           refs=getattr(ds, "refs", {}), results_odds=getattr(ds, "results_odds", {}))


# ============================================================ team model
def team_model(ds):
    teams, fixtures = ds.teams, ds.fixtures
    done = fixtures[fixtures["finished"] & fixtures["xg_h"].notna()]
    last_gw = int(done["event"].max()) if len(done) else 0
    dcs = ds.hist.groupby(["fixture", "team"])["defensive_contribution"].sum().to_dict() if len(ds.hist) else {}

    m = pd.DataFrame([dict(
        id=r.id, h=r.team_h, a=r.team_a, ev=r.event, w=TEAM_DECAY ** (last_gw - r.event),
        ph=(1 - GOAL_BLEND) * r.xg_h + GOAL_BLEND * r.hs, pa=(1 - GOAL_BLEND) * r.xg_a + GOAL_BLEND * r.as_,
        xh=r.xg_h, xa=r.xg_a, gh=r.hs, ga=r.as_,
        dch=dcs.get((r.id, r.team_h), 0.0), dca=dcs.get((r.id, r.team_a), 0.0),
    ) for r in done.rename(columns={"as": "as_"}).itertuples()])

    ids = sorted(teams["id"].astype(int))
    att = {t: 1.0 for t in ids}
    dfn = {t: 1.0 for t in ids}
    if m.empty:
        prior = getattr(ds, "team_prior", {}) or {}
        att = {t: prior.get(t, (1.0, 1.0))[0] for t in ids}
        dfn = {t: prior.get(t, (1.0, 1.0))[1] for t in ids}
        return dict(mu_h=1.45, mu_a=1.2, att=att, dfn=dfn, gen={t: 1.0 for t in ids}, last_gw=0, m=m, ids=ids)

    mu_h, mu_a = float(np.average(m.ph, weights=m.w)), float(np.average(m.pa, weights=m.w))
    prior = getattr(ds, "team_prior", {}) or {}
    k = (TEAM_START_MATCHES if prior and USE_TEAM_START else TEAM_PRIOR_MATCHES) * (mu_h + mu_a) / 2
    # vectorised fit (same maths as a per-team loop, much faster)
    pos_of = {t: i for i, t in enumerate(ids)}
    hi, ai = m.h.map(pos_of).to_numpy(), m.a.map(pos_of).to_numpy()
    w, ph, pa = m.w.to_numpy(), m.ph.to_numpy(), m.pa.to_numpy()
    nT = len(ids)
    a0 = np.array([prior.get(t, (1.0, 1.0))[0] for t in ids])
    d0 = np.array([prior.get(t, (1.0, 1.0))[1] for t in ids])
    bc = lambda idx, v: np.bincount(idx, weights=v, minlength=nT)
    made = bc(hi, w * ph) + bc(ai, w * pa)
    allowed = bc(hi, w * pa) + bc(ai, w * ph)
    A, Dv = np.ones(nT), np.ones(nT)
    for _ in range(40):
        na = (made + k * a0) / (bc(hi, w * mu_h * Dv[ai]) + bc(ai, w * mu_a * Dv[hi]) + k)
        nd = (allowed + k * d0) / (bc(hi, w * mu_a * A[ai]) + bc(ai, w * mu_h * A[hi]) + k)
        A = na / math.exp(np.mean(np.log(na)))
        Dv = nd / math.exp(np.mean(np.log(nd)))
    att = {t: float(A[i]) for i, t in enumerate(ids)}
    dfn = {t: float(Dv[i]) for i, t in enumerate(ids)}

    vf = venue_factors(m, ids, att, dfn, mu_h, mu_a)
    form = recent_form(m, ids, att, dfn, mu_h, mu_a)

    mean_dc = float(np.average(np.r_[m.dch, m.dca], weights=np.r_[m.w, m.w])) or 1.0
    gen = {}
    for t in ids:
        H, A = m[m.h == t], m[m.a == t]
        forced = (H.w * H.dca).sum() + (A.w * A.dch).sum()
        gen[t] = ((forced + 3 * mean_dc) / (H.w.sum() + A.w.sum() + 3)) / mean_dc
    return dict(mu_h=mu_h, mu_a=mu_a, att=att, dfn=dfn, gen=gen, last_gw=last_gw, m=m, ids=ids, vf=vf, form=form,
                pen=penalty_rates(ds, m, ids), kp=key_player_effects(ds, m, ids, att, dfn, mu_h, mu_a), kp_q={})


def key_player_candidates(ds, m, ids):
    """Per team: the three most-used keepers and defenders (defence) and two biggest xG + xA midfielders and
    forwards (attack) this season, from league games."""
    h = ds.hist
    if h is None or not len(h) or m.empty:
        return {}
    h = h[h["fixture"].isin(set(m.id))]
    pos = ds.players.set_index("id")["element_type"].to_dict() if len(ds.players) else {}
    agg = h.groupby(["team", "element"]).agg(mins=("minutes", "sum"),
                                             xgi=("expected_goal_involvements", "sum") if "expected_goal_involvements" in h else ("minutes", "size"))
    out = {}
    for t in ids:
        if t not in agg.index.get_level_values(0):
            continue
        g = agg.loc[t].reset_index()
        g["pos"] = g["element"].map(pos)
        d = g[g["pos"].isin([1, 2])].nlargest(3, "mins")
        a = g[g["pos"].isin([3, 4]) & (g["mins"] >= 270)].nlargest(2, "xgi")
        out[t] = dict(dfn=[int(x) for x in d["element"]], att=[int(x) for x in a["element"]])
    return out


def key_player_effects(ds, m, ids, att, dfn, mu_h, mu_a):
    """For each team and side, the player whose absence moved the team most: residual (actual xG over what the
    ratings expected) in games he played 60+ against games he played under 30, each relative to the team's
    all-games residual, shrunk by games in each group and capped. Stored whether or not he is fit: the fixture
    weights it by his chance of playing."""
    if not USE_KEY_PLAYERS or m.empty or ds.hist is None or not len(ds.hist):
        return {}
    cands = key_player_candidates(ds, m, ids)
    mins = ds.hist[ds.hist["fixture"].isin(set(m.id))].groupby(["fixture", "element"])["minutes"].sum().to_dict()
    out = {}
    lo, hi = math.log(1 - KEY_PLAYER_CAP), math.log(1 + KEY_PLAYER_CAP)
    for t in ids:
        H, A = m[m.h == t], m[m.a == t]
        g = pd.concat([
            pd.DataFrame(dict(id=H.id, w=H.w, made=H.ph, allowed=H.pa, xf=H.xh, xa=H.xa,
                              em=mu_h * att[t] * H.a.map(dfn), ea=mu_a * dfn[t] * H.a.map(att))),
            pd.DataFrame(dict(id=A.id, w=A.w, made=A.pa, allowed=A.ph, xf=A.xa, xa=A.xh,
                              em=mu_a * att[t] * A.h.map(dfn), ea=mu_h * dfn[t] * A.h.map(att)))])
        if len(g) < 6:
            continue
        for side, obs, exp, raw in (("dfn", "allowed", "ea", "xa"), ("att", "made", "em", "xf")):
            base = (g.w * g[obs]).sum() / max(1e-9, (g.w * g[exp]).sum())
            best = None
            for pid in cands.get(t, {}).get(side, []):
                pm = g.id.map(lambda f: mins.get((f, pid), 0.0))
                W, WO = g[pm >= 60], g[pm < 30]
                if len(W) < 2 or len(WO) < 2:
                    continue
                r_w = (W.w * W[obs]).sum() / max(1e-9, (W.w * W[exp]).sum()) / base
                r_wo = (WO.w * WO[obs]).sum() / max(1e-9, (WO.w * WO[exp]).sum()) / base
                lw = max(lo, min(hi, math.log(r_w) * len(W) / (len(W) + KEY_PLAYER_K)))
                lwo = max(lo, min(hi, math.log(r_wo) * len(WO) / (len(WO) + KEY_PLAYER_K)))
                size = abs(lwo - lw)
                if best is None or size > best["size"]:
                    best = dict(pid=pid, e_with=math.exp(lw), e_wo=math.exp(lwo), n_with=int(len(W)), n_wo=int(len(WO)),
                                size=size, raw_with=float(W[raw].mean()), raw_wo=float(WO[raw].mean()),
                                share=float(len(W) / len(g)))
            if best:
                out[(t, side)] = best
    return out


def key_player_q(ds, rates, gws, gw_dates, tm_kp=None):
    """Chance each key player plays a real part in each upcoming gameweek: availability (status, chance of playing,
    expected-back date) times his start chance plus half his bench-appearance chance."""
    q = {}
    need = {e["pid"] for e in (tm_kp or {}).values()}
    if not need or ds.players.empty:
        return q
    for p in ds.players[ds.players["id"].isin(need)].to_dict("records"):
        pid = int(p["id"])
        r = rates.get(pid)
        if not r:
            continue
        play = min(1.0, r["p60"] + 0.5 * r["p1"])
        av = availability(p, gw_dates, gws)
        for g, a in zip(gws, av):
            q[(pid, g)] = a * play
            q[(pid, g, "av")] = a
        q[(pid, "now")] = dict(av=av[0] if av else 1.0, play=play, status=str(p.get("status", "a")),
                               chance=p.get("chance_of_playing_next_round"), news=_text(p.get("news")))
    return q


def key_player_factor(tm, t, side, gw):
    """Multiplier on a team's attack (side "att") or goals conceded ("dfn") for a gameweek from its key player."""
    e = (tm.get("kp") or {}).get((t, side))
    if not e or gw is None:
        return 1.0
    avg = e["share"] * e["e_with"] + (1 - e["share"]) * e["e_wo"]     # what the season rating already assumes
    if KEY_PLAYER_MODE == "out":
        a = (tm.get("kp_q") or {}).get((e["pid"], gw, "av"))
        if a is None or a >= 1:
            return 1.0
        return (a * avg + (1 - a) * e["e_wo"]) / avg
    q = (tm.get("kp_q") or {}).get((e["pid"], gw))
    if q is None:
        return 1.0
    return (q * e["e_with"] + (1 - q) * e["e_wo"]) / avg


def recent_form(m, ids, att, dfn, mu_h, mu_a, n=FORM_N):
    """Each team's last n matches against what its overall rating predicted for those games:
    above 1 means hotter than its rating, below 1 colder. Shrunk towards 1 for small samples."""
    out = {}
    mu = (mu_h + mu_a) / 2
    for t in ids:
        g = m[(m.h == t) | (m.a == t)].sort_values("ev").tail(n)
        if g.empty:
            out[t] = dict(att=1.0, dfn=1.0, n=0, xg=0.0, xga=0.0)
            continue
        home = g.h == t
        made = np.where(home, g.ph, g.pa).sum()
        allowed = np.where(home, g.pa, g.ph).sum()
        exp_made = np.where(home, mu_h * att[t] * g.a.map(dfn), mu_a * att[t] * g.h.map(dfn)).sum()
        exp_allowed = np.where(home, mu_a * dfn[t] * g.a.map(att), mu_h * dfn[t] * g.h.map(att)).sum()
        k = FORM_PRIOR_MATCHES * mu
        out[t] = dict(att=float((made + k) / (exp_made + k)), dfn=float((allowed + k) / (exp_allowed + k)), n=int(len(g)),
                      xg=float(np.where(home, g.xh, g.xa).sum()), xga=float(np.where(home, g.xa, g.xh).sum()))
    return out


def penalty_rates(ds, m, ids):
    """Penalty xG each team wins per match, shrunk towards the league average."""
    sh = ds.shots
    if sh is None or not len(sh) or m.empty:
        return {t: PEN_XG * 0.12 for t in ids}
    fx = set(m.id)
    pens = sh[sh["pen"] & sh["fixture"].isin(fx)].groupby("team")["xg"].sum().to_dict()
    games = {t: int(((m.h == t) | (m.a == t)).sum()) for t in ids}
    league = sum(pens.values()) / max(1, sum(games.values()))
    return {t: (pens.get(t, 0.0) + PEN_PRIOR_MATCHES * league) / (games[t] + PEN_PRIOR_MATCHES) for t in ids}


def venue_factors(m, ids, att, dfn, mu_h, mu_a):
    """How much better or worse each team attacks and defends at home and away than its overall rating
    implies, shrunk towards no difference until there are enough matches at that venue."""
    one = {"ah": 1.0, "aa": 1.0, "dh": 1.0, "da": 1.0}
    if VENUE_PRIOR_MATCHES is None or m.empty:
        return {t: dict(one) for t in ids}
    out = {}
    for t in ids:
        H, A = m[m.h == t], m[m.a == t]
        kh, ka = VENUE_PRIOR_MATCHES * mu_h, VENUE_PRIOR_MATCHES * mu_a
        f = lambda obs, exp, k: float((obs + k) / (exp + k))
        out[t] = dict(
            ah=f((H.w * H.ph).sum(), (H.w * mu_h * att[t] * H.a.map(dfn)).sum(), kh),   # attack at home
            aa=f((A.w * A.pa).sum(), (A.w * mu_a * att[t] * A.h.map(dfn)).sum(), ka),   # attack away
            dh=f((H.w * H.pa).sum(), (H.w * mu_a * dfn[t] * H.a.map(att)).sum(), ka),   # conceding at home
            da=f((A.w * A.ph).sum(), (A.w * mu_h * dfn[t] * A.h.map(att)).sum(), kh),   # conceding away
        )
    return out


def team_profiles(ds, tm):
    """xG created and conceded per match by shot category, versus league average."""
    sh = ds.shots[~ds.shots["pen"]]
    m = tm["m"]
    ids = tm["ids"]
    if sh.empty or m.empty:
        return {t: {"def": {}, "att": {}} for t in ids}, {}
    with_shots = set(sh["fixture"])
    m = m[m["id"].isin(with_shots)]
    w_of = dict(zip(m["id"], m["w"]))
    sh = sh[sh["fixture"].isin(w_of)].assign(w=lambda d: d["fixture"].map(w_of))
    tagged = []
    for c in CATS:
        mask = sh["zone"].eq(c) if c in ZONES else sh["head"] if c == "head" else sh["sit"].eq(c)
        tagged.append(sh[mask].assign(cat=c))
    tagged = pd.concat(tagged)
    tagged["wxg"] = tagged["w"] * tagged["xg"]
    made = tagged.groupby(["team", "cat"])["wxg"].sum()
    allowed = tagged.groupby(["opp", "cat"])["wxg"].sum()
    games = {t: m.loc[(m.h == t) | (m.a == t), "w"].sum() for t in ids}
    total_games = sum(games.values())
    league = {c: tagged.loc[tagged.cat == c, "wxg"].sum() / total_games for c in CATS}
    prof = {}
    for t in ids:
        prof[t] = {"def": {}, "att": {}}
        for c in CATS:
            for side, series in (("def", allowed), ("att", made)):
                v = float(series.get((t, c), 0.0))
                pm = (v + TEAM_PRIOR_MATCHES * league[c]) / (games[t] + TEAM_PRIOR_MATCHES)
                prof[t][side][c] = {"pm": pm, "idx": pm / league[c] if league[c] else 1.0}
    for side in ("def", "att"):
        for c in CATS:
            order = sorted(ids, key=lambda t: -prof[t][side][c]["pm"])
            for i, t in enumerate(order):
                prof[t][side][c]["most"] = i + 1      # 1 = highest in the league
    return prof, league


def team_table(ds, tm):
    m = tm["m"]
    out = {}
    for t in tm["ids"]:
        H, A = m[m.h == t], m[m.a == t]
        n = len(H) + len(A)
        out[t] = dict(
            n=n,
            xgf=(H.xh.sum() + A.xa.sum()) / n if n else None, xga=(H.xa.sum() + A.xh.sum()) / n if n else None,
            xgf_h=H.xh.mean() if len(H) else None, xgf_a=A.xa.mean() if len(A) else None,
            xga_h=H.xa.mean() if len(H) else None, xga_a=A.xh.mean() if len(A) else None,
            cs=(((H.ga == 0).sum() + (A.gh == 0).sum()) / n) if n else None,
        )
    for key, reverse in (("xgf", True), ("xga", False)):
        order = sorted([t for t in out if out[t][key] is not None], key=lambda t: -out[t][key] if reverse else out[t][key])
        for i, t in enumerate(order):
            out[t]["r_" + key] = i + 1   # xgf: 1 = creates most; xga: 1 = concedes least
    # home and away form
    for t in tm["ids"]:
        H, A = m[m.h == t].sort_values("ev"), m[m.a == t].sort_values("ev")
        out[t]["home"] = venue_block([(r.ev, r.gh, r.ga, r.xh, r.xa) for r in H.itertuples()])
        out[t]["away"] = venue_block([(r.ev, r.ga, r.gh, r.xa, r.xh) for r in A.itertuples()])
        out[t]["vf"] = {k: round(v, 3) for k, v in tm.get("vf", {}).get(t, {}).items()}
    for side in ("home", "away"):
        have = [t for t in out if out[t][side]]
        for key, rev in (("xgf", True), ("xga", False), ("ppg", True)):
            for i, t in enumerate(sorted(have, key=lambda t: -out[t][side][key] if rev else out[t][side][key])):
                out[t][side]["r_" + key] = i + 1   # 1 = best in the league at that venue
    return out


def venue_block(rows):
    """Record at one venue: results, goals, xG, last five."""
    if not rows:
        return None
    n = len(rows)
    w = sum(1 for r in rows if r[1] > r[2]); d = sum(1 for r in rows if r[1] == r[2]); l = n - w - d
    return dict(n=n, w=w, d=d, l=l, gf=int(sum(r[1] for r in rows)), ga=int(sum(r[2] for r in rows)),
                xgf=round(float(np.mean([r[3] for r in rows])), 2), xga=round(float(np.mean([r[4] for r in rows])), 2),
                ppg=round((3 * w + d) / n, 2),
                form="".join("W" if r[1] > r[2] else "D" if r[1] == r[2] else "L" for r in rows[-5:]))


def fixture_lambdas(tm, h, a, venue=None, gw=None):
    venue = VENUE_IN_MODEL if venue is None else venue
    kh = key_player_factor(tm, h, "att", gw) * key_player_factor(tm, a, "dfn", gw)
    ka = key_player_factor(tm, a, "att", gw) * key_player_factor(tm, h, "dfn", gw)
    vf = tm.get("vf") if venue else None
    vh, va = (vf.get(h), vf.get(a)) if vf else (None, None)
    one = {"ah": 1.0, "aa": 1.0, "dh": 1.0, "da": 1.0}
    vh, va = vh or one, va or one
    fm = tm.get("form") or {}
    one_f = {"att": 1.0, "dfn": 1.0}
    fh, fa = fm.get(h, one_f), fm.get(a, one_f)
    return (kh * tm["mu_h"] * tm["att"][h] * vh["ah"] * tm["dfn"][a] * va["da"] * fh["att"] ** FORM_W_ATT * fa["dfn"] ** FORM_W_DEF,
            ka * tm["mu_a"] * tm["att"][a] * va["aa"] * tm["dfn"][h] * vh["dh"] * fa["att"] ** FORM_W_ATT * fh["dfn"] ** FORM_W_DEF)


# ========================================================== player model
def _shrink(num, den, prior, weight):
    return (num + prior * weight) / (den + weight)


def _text(v) -> str:
    return "" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)


# Who plays (v6.48). A fitted model of each player's chances of starting (60+ minutes) and of coming off the bench
# (1-59), given he's available. It replaces the old rule (a recency-weighted share of the last five games), which
# couldn't tell a player back from injury from one who'd been dropped, and over-trusted a single start or benching.
# Multinomial logit, fitted on 2025/26 and 2026/27 to GW14 (available players only; injury flags still apply on top
# through availability()). Tested the other way round: fitted on one season, scored on the other. See MINUTES_TEST.
USE_MINUTES_MODEL = True
MINUTES_FEATURES = ["const", "p60_rule", "p1_rule", "started_last", "starts_last3", "season_start", "season_play",
                    "sub_last3", "zero_run", "starter_before_zeros", "flag_just_lifted", "mins_last", "gk", "fwd",
                    "games_so_far"]
# v6.61, tested and switched OFF: four more features, his latest cup or European game since the last league round
# (started 60+, unused, or 1-59) and how crowded his position is (team-mates' season start rates against the starters
# that position usually fills). Better calibrated out of sample in all three splits (60+ Brier 0.1109 -> 0.1104 and
# 0.1051 -> 0.1049, log-likelihood -0.6244 -> -0.6190 and -0.5742 -> -0.5727), but points were mixed: this season
# MAE 2.0096 -> 2.0076 and RMSE 2.8169 -> 2.8144; last season RMSE 2.7988 -> 2.7982 but MAE 1.9665 -> 1.9701 and bias
# +0.018 -> +0.028. It also barely moved the case that prompted it (Konsa 0.86 -> 0.87).
USE_MINUTES_EXTRAS = False
MINUTES_EXTRAS = ["cup60", "cup0", "cupsub", "crowd"]
MINUTES_COEF_EXTRAS = [   # fitted on both seasons to GW14, for MINUTES_FEATURES + MINUTES_EXTRAS
    [-1.235, -0.352, -0.539, -0.307, 0.381, -0.658, 2.3, 0.721, -1.788, 0.316, 1.033, 0.692, -3.367, 0.367, 0.667, 0.541, -0.523, 0.449, -0.566],
    [-1.734, -0.218, -0.854, -1.616, 0.582, 0.615, 2.113, 0.318, -2.046, 0.631, 1.32, 4.013, -0.663, -0.119, 0.655, 0.313, -0.455, 0.457, -1.099]]
# Model 2026.12-e: two more kinds of input (25 Dec 2026), each with its own switch. With both off, the settings and the chances
# are those of 2026.12-d.
# 1. Players just back from injury (minutes_return). A game missed through injury, illness or a ban looked exactly like being left
#    out: two games after a flag, regulars were given 64% to play an hour and 73% did. "back" is 0.6 to the power of games since
#    the last one he missed for that reason (0 = he missed the latest), up to four games; "back_regular" is that times his start
#    rate in the games he was fit for; "back_long" times how long he was out (8 games = 1).
# 2. FPL's starting price (price_places). "queue" is where it ranks him among his club's available players at his position, against
#    the places that position fills (PRICE_PLACES): the dearest four midfielders usually start, the sixth usually doesn't, and in
#    August one team sheet says less than that. It and "early" fade as games are played (exp(-(games so far - 1) / 4)).
USE_MINUTES_RETURN = True
MINUTES_RETURN = ["back", "back_regular", "back_long"]
RETURN_FADE, RETURN_GAMES, RETURN_LONG = 0.6, 4, 8
USE_MINUTES_PRICE = True
MINUTES_PRICE = ["queue", "early"]
PRICE_PLACES, PRICE_FADE = {1: 1, 2: 4, 3: 4, 4: 1.3}, 4
# 3. No minutes yet this season (30 Dec 2026), used together with the two above.
#    "newcomer": no minutes yet this season and fewer than 900 last season; grows over the first ten games. For him the "back"
#    inputs are left out: being back from an injury says nothing about a place he never had (a doubt with no minutes all
#    season was given 19% to come on; 8% did).
#    "regular_waiting": no minutes yet this season, but 900 or more last season: 21% to 35% came on, we said 11% to 22%.
#    Not for keepers: a keeper still waiting after a few weeks is somebody's reserve now (6% said with it, 2% played).
#    Tested and left out: the share of his games he finishes. Chances of an hour got better (ever-presents who never come off
#    were given 89%, 92% did), but points didn't (-0.001, se 0.004, this season worse).
USE_MINUTES_HABIT = True
MINUTES_HABIT = ["newcomer", "regular_waiting"]
# 4. Rested in a quick turnaround (1 Jan 2027), used together with the three above. "rested": he played an hour or more, then began on
#    the bench (30 minutes or fewer, not injured or banned) in a match within REST_GAP days of it. Three seasons, 381 cases: we said 38%
#    to play an hour next time, 47.5% did. Benched after a normal week, the figures were already about right. Not for keepers.
#    It wears off: later weeks keep REST_FADE of it, then that much again (rest_later), because only some of these were rests.
#    Found by looking at the same three seasons it was tested on. Tested and left out: fewer minutes for starters with another match
#    within REST_GAP days (chances a little better overall, that group's own no better).
USE_MINUTES_REST = True
MINUTES_REST = ["rested"]
REST_GAP, REST_FADE = 4.2, 0.6
# [1-59 minutes, 60+ minutes] against not playing, one per name in MINUTES_FEATURES, then MINUTES_RETURN, then MINUTES_PRICE. By
# which new inputs are on ("habit": the first three kinds, "rest": all four). Fitted on 2024/25, 2025/26 and 2026/27 to GW16, players owned by 1% or more counting three times.
MINUTES_COEF = {
    "none": [   # model 2026.12-d
        [-1.664, 0.045, -0.121, -0.133, 0.166, -0.398, 2.079, 0.571, -1.773, 0.305, 1.022, 0.477, -2.864, 0.412, 0.573],
        [-2.719, 0.298, -0.419, -1.351, 0.297, 0.969, 1.851, 0.131, -2.079, 0.618, 1.303, 3.706, -0.224, 0.141, 0.629]],
    "return": [
        [-1.675, 0.77, 0.672, -0.129, 0.276, -0.599, 2.044, 0.237, -1.527, -0.04, -0.287, 0.156, -2.607, 0.389, 0.252,
         1.176, 0.156, 1.74],
        [-2.512, 1.193, -0.231, -1.442, 0.534, 0.769, 1.676, 0.35, -1.922, 0.251, -0.199, 3.235, -0.173, 0.195, 0.202,
         0.959, 1.327, 1.385]],
    "price": [
        [-1.921, 0.16, 0.129, -0.146, 0.229, -0.411, 2.038, 0.381, -1.589, -0.069, 1.271, 0.353, -2.632, 0.416, 0.801,
         -1.051, 1.132],
        [-2.698, 0.321, -0.915, -1.42, 0.468, 1.057, 1.712, 0.442, -2.101, 0.442, 1.542, 3.432, -0.206, 0.223, 0.814,
         -1.597, 1.24]],
    "both": [
        [-1.965, 0.771, 0.624, -0.102, 0.253, -0.612, 1.969, 0.22, -1.566, -0.08, -0.289, 0.071, -2.548, 0.418, 0.627,
         1.067, 0.251, 1.769, -1.033, 1.083],
        [-2.815, 1.167, -0.312, -1.399, 0.514, 0.721, 1.618, 0.334, -1.967, 0.2, -0.202, 3.119, -0.105, 0.222, 0.632,
         0.837, 1.431, 1.375, -1.579, 1.216]],
    "habit": [
        [-1.948, 1.011, 0.807, -0.169, 0.283, -0.499, 1.64, 0.357, -0.964, -0.253, -0.105, 0.18, -2.501, 0.438, 0.531,
         0.791, 0.28, 1.753, -0.923, 0.863, -1.226, 0.715],
        [-2.776, 1.364, -0.163, -1.455, 0.546, 0.818, 1.352, 0.456, -1.374, 0.026, -0.073, 3.209, -0.081, 0.239, 0.516,
         0.624, 1.466, 1.296, -1.472, 0.968, -1.536, 1.012]],
    "rest": [
        [-1.948, 1.006, 0.808, -0.154, 0.261, -0.488, 1.634, 0.362, -0.956, -0.256, -0.103, 0.186, -2.498, 0.438, 0.523,
         0.793, 0.279, 1.747, -0.925, 0.865, -1.229, 0.712, 0.251],
        [-2.789, 1.349, -0.18, -1.408, 0.503, 0.828, 1.346, 0.484, -1.332, 0.009, -0.059, 3.237, -0.069, 0.241, 0.492,
         0.645, 1.473, 1.254, -1.473, 0.973, -1.547, 1.008, 0.698]],
}
# The same fitted without 2025/26. Last season's backtest always uses these, so its games are never scored with settings
# that were fitted on them (see backtest_last_season).
MINUTES_COEF_NOT_LAST = {
    "none": [
        [-1.216, 1.031, 0.441, -0.519, -0.156, -0.343, 0.941, 0.386, -1.725, 0.254, 1.297, 1.03, -3.774, 0.381, 0.529],
        [-2.382, 1.407, -0.419, -1.548, -0.48, 0.881, 1.154, 0.436, -2.086, 0.862, 1.623, 4.33, -0.286, 0.132, 0.385]],
    "return": [
        [-1.605, 1.184, 1.001, -0.184, 0.017, -0.629, 1.847, -0.006, -1.426, -0.189, -0.317, 0.201, -2.484, 0.326, 0.269,
         1.092, 0.33, 1.653],
        [-2.55, 1.662, -0.177, -1.463, 0.214, 0.74, 1.597, 0.376, -1.802, 0.381, -0.224, 3.271, -0.239, 0.148, 0.22,
         0.926, 1.316, 1.169]],
    "price": [
        [-1.882, 0.641, 0.595, -0.165, -0.065, -0.411, 1.812, 0.082, -1.471, -0.191, 1.152, 0.352, -2.489, 0.357, 0.816,
         -0.941, 1.062],
        [-2.87, 0.915, -0.65, -1.403, 0.121, 1.023, 1.59, 0.388, -1.951, 0.548, 1.375, 3.403, -0.24, 0.18, 0.918,
         -1.603, 1.316]],
    "both": [
        [-1.924, 1.182, 0.968, -0.161, 0.007, -0.633, 1.771, -0.015, -1.448, -0.232, -0.329, 0.123, -2.423, 0.353, 0.654,
         1.036, 0.406, 1.636, -0.933, 1.024],
        [-2.955, 1.619, -0.242, -1.422, 0.219, 0.7, 1.53, 0.369, -1.83, 0.325, -0.238, 3.156, -0.173, 0.174, 0.741,
         0.86, 1.404, 1.102, -1.598, 1.289]],
    "habit": [
        [-1.9, 1.349, 1.087, -0.209, 0.039, -0.584, 1.571, 0.109, -0.993, -0.351, -0.107, 0.217, -2.366, 0.37, 0.551,
         0.745, 0.508, 1.526, -0.823, 0.77, -0.955, 0.786],
        [-2.922, 1.764, -0.132, -1.46, 0.25, 0.743, 1.372, 0.473, -1.384, 0.21, -0.08, 3.232, -0.139, 0.188, 0.629,
         0.642, 1.483, 0.979, -1.49, 1.023, -1.244, 1.04]],
    "rest": [
        [-1.901, 1.338, 1.086, -0.189, 0.016, -0.577, 1.568, 0.116, -0.979, -0.357, -0.102, 0.227, -2.359, 0.371, 0.541,
         0.748, 0.509, 1.516, -0.826, 0.773, -0.96, 0.782, 0.36],
        [-2.939, 1.743, -0.144, -1.419, 0.218, 0.746, 1.372, 0.495, -1.345, 0.194, -0.067, 3.259, -0.126, 0.19, 0.608,
         0.66, 1.488, 0.947, -1.491, 1.032, -1.254, 1.037, 0.67]],
}
# 3. What managers know (crowd_minutes): on top of that chance, players whom more managers own, or have been buying this week,
#    play an hour more often than we said, because managers act on team news we don't hold. p: our own chance (as log odds); buy: the
#    log of ownership now over a week ago (at most 0.7 either way); own: the log of the percentage who own him.
USE_CROWD_MINUTES = True
CROWD_COEF = {'p': 0.973, 'buy': 0.838, 'own': 0.074, 'const': -0.033}
CROWD_COEF_NOT_LAST = {'p': 0.958, 'buy': 0.695, 'own': 0.087, 'const': -0.051}
MINS_IF_START, MINS_IF_SUB = 85.5, 22.3       # average minutes when a player gets 60+, and when he gets 1-59 (OWN_MINUTES replaces them)
# Minutes when he plays (30 Dec 2026): his own average in games of 60+, not 85.5 for everyone. A man who never comes off plays 90,
# a winger taken off every week 77. pos: where each position starts; games: how many games that counts for; last: what one of
# last season's games counts for; sub: minutes when he gets 1-59 = first + second x his chance of an hour (regulars who miss
# the hour still play about 35, players on the fringe about 15). Better in 89 of 89 gameweeks for minutes in games of 60+.
USE_OWN_MINUTES = True
OWN_MINUTES = dict(pos={1: 89.9, 2: 87.4, 3: 82.7, 4: 81.4}, games=3.39, last=0.17, sub=(14.5, 23.0))
OWN_MINUTES_NOT_LAST = dict(pos={1: 89.9, 2: 87.4, 3: 82.4, 4: 81.6}, games=3.45, last=0.15, sub=(14.2, 23.7))
# The chance behind each of FPL's flags (30 Dec 2026). Flagged players play less often than FPL's figure once the rest of
# our forecast is right. Fitted on three seasons; later weeks rise by 25 points a week from here, as before.
USE_FLAG_CHANCE = True
FLAG_CHANCE = {75: 0.66, 50: 0.37, 25: 0.09}
FLAG_CHANCE_NOT_LAST = {75: 0.69, 50: 0.38, 25: 0.12}
# How soon they come back (1 Jan 2027), weeks two onwards: the share of his normal chance an injured or doubtful player has, against
# fit players the same number of weeks ahead (everyone is still projected as if fit). Measured on nine seasons of weekly flags
# (research/older-seasons). "unknown": no return date, by weeks ahead (the last figure holds from then on). "date": by days from
# FPL's date to his club's match, as (from this many days, share). 75, 50, 25: FPL's doubts, by weeks ahead. The coming week is
# FLAG_CHANCE's; bans and players away have their own rules. Before: 25 points a week, and 0% then 85% either side of the date.
# "due": the coming match when FPL's date has come and he's still listed as injured (85% before; it was 41% over nine seasons, 753 cases,
# and 8% in the last three, 81 cases); the weeks after are then counted from that match. Otherwise the coming week doesn't change. The 20% in the two weeks before a date is nearer recent seasons (15-19%) than all nine (26-30%).
USE_RETURN_SHARE = True
RETURN_SHARE = {"due": 0.30, "unknown": [0.18, 0.34, 0.50, 0.64, 0.75, 0.82, 0.92, 1.0],
                "date": [(-999, 0.0), (-14, 0.20), (0, 0.59), (4, 0.77), (8, 0.98), (15, 1.0)],
                75: [0.84, 0.91, 0.97, 1.0], 50: [0.67, 0.83, 0.97, 1.0], 25: [0.43, 0.68, 0.83, 0.95, 1.0]}
RETURN_SHARE_NOT_LAST = {"due": 0.30, "unknown": [0.20, 0.37, 0.53, 0.67, 0.77, 0.84, 0.93, 1.0],
                         "date": [(-999, 0.0), (-14, 0.20), (0, 0.62), (4, 0.80), (8, 0.99), (15, 1.0)],
                         75: [0.85, 0.91, 0.97, 1.0], 50: [0.69, 0.83, 0.97, 1.0], 25: [0.46, 0.71, 0.87, 1.0]}
MINUTES_TEST = dict(rows=dict(last=22230, this=7314),
                    brier_60=dict(rule=[0.1127, 0.1124], model=[0.0991, 0.0958]),        # [this season, last season]
                    brier_no_play=dict(rule=[0.1117, 0.1085], model=[0.0983, 0.0924]),
                    # points, same players both ways, coefficients from the other season, team cap off:
                    mae=dict(rule=[2.079, 2.040], model=[2.059, 2.020]), rmse=dict(rule=[2.882, 2.900], model=[2.858, 2.852]),
                    bias_5plus=dict(rule=[0.60, 0.80], model=[0.27, 0.09]))


def own_minutes(pos, mins, prior=None):
    """His average minutes in games of 60+, pulled towards last season's (prior: m60, n60) and his position's."""
    o, m = OWN_MINUTES, np.minimum(np.asarray(mins, float), 90)
    m = m[m >= 60]
    n, was = ((prior or {}).get("n60") or 0) * o["last"], (prior or {}).get("m60") or 0.0
    return float((m.sum() + n * was + o["games"] * o["pos"][pos]) / (len(m) + n + o["games"]))


def expected_minutes(r):
    """Minutes he can expect if he's available, from his chances of 60+ and of 1-59."""
    if not USE_OWN_MINUTES or "m60" not in r:
        return r["p60"] * MINS_IF_START + r["p1"] * MINS_IF_SUB
    a, b = OWN_MINUTES["sub"]
    return r["p60"] * r["m60"] + r["p1"] * (a + b * r["p60"])


def minutes_features(g, status, prev_status, pos, extra=()):
    """g: one player's finished gameweeks (event, mins, starts), oldest first. extra: the inputs that
    are switched on (see minutes_design)."""
    rm = g["mins"].to_numpy()[::-1][:5]
    if not len(rm):
        return None
    st = (g["starts"].to_numpy()[::-1][:5] > 0) | (rm >= 60)
    w = np.array(MINUTE_WEIGHTS[: len(rm)])
    zero_run = 0
    for m_ in rm:
        if m_ > 0:
            break
        zero_run += 1
    allm = g["mins"].to_numpy()[::-1]
    before = allm[zero_run:zero_run + 5]
    return np.array([
        1.0, float((w * (rm >= 60)).sum() / w.sum()), float((w * ((rm > 0) & (rm < 60))).sum() / w.sum()),
        float(st[0]), float(st[:3].mean()), float(((g["starts"] > 0) | (g["mins"] >= 60)).mean()),
        float((g["mins"] > 0).mean()), float(((rm[:3] > 0) & (rm[:3] < 60)).mean()), min(zero_run, 5) / 5,
        float((before >= 60).mean()) if zero_run and len(before) else 0.0,
        float(prev_status != "a" and status == "a"), rm[0] / 90, float(pos == 1), float(pos == 4),
        min(len(g), 10) / 10, *extra])


def minutes_extras(ds, h, last_gw, status, pos):
    """v6.61 features. Cup and European games: his minutes in his team's latest cup match since the last league
    round and before the next deadline (started 60+, didn't play, or 1-59). Crowding: how many regular starters the
    rest of his club's available players at his position add up to (their season start rates), against how many
    that position usually fills (60+ minute players a game over the last five rounds). A crowded position means
    fewer minutes to go round, so a fit regular coming back shows up in his team-mates' numbers."""
    out = {}
    fx = ds.fixtures
    nxt = fx.loc[~fx["finished"] & fx["kickoff"].notna(), "kickoff"]
    deadline = pd.to_datetime(nxt, utc=True).min() if len(nxt) else None
    lastk = fx.loc[fx["finished"] & (fx["event"] == last_gw) & fx["kickoff"].notna(), "kickoff"]
    since = pd.to_datetime(lastk, utc=True).max() if len(lastk) else None
    cup = {}
    cm = getattr(ds, "cup_mins", None)
    if cm is not None and len(cm) and since is not None and deadline is not None:
        c = cm.assign(ko=pd.to_datetime(cm["kickoff"], utc=True))
        c = c[(c.ko > since) & (c.ko < deadline)].sort_values("ko")
        cup = c.groupby("player")["minutes"].last().to_dict()
    team = dict(zip(ds.players["id"].astype(int), ds.players["team"].astype(int)))
    hp = ds.hist.assign(pos=ds.hist["element"].map(pos), s60=(ds.hist["minutes"] >= 60).astype(float))
    hp = hp[(hp["event"] <= last_gw) & (hp["event"] >= last_gw - 4)]
    slots = hp.groupby(["team", "event", "pos"])["s60"].sum().groupby(["team", "pos"]).mean().to_dict()
    ss = {int(pid): float(((g["starts"] > 0) | (g["mins"] >= 60)).mean()) for pid, g in h.groupby("element")}
    tot = {}
    for pid, v in ss.items():
        if status.get(pid, "a") == "a" and pid in team and pid in pos:
            tot[(team[pid], pos[pid])] = tot.get((team[pid], pos[pid]), 0.0) + v
    for pid in ss:
        if pid not in team or pid not in pos:
            continue
        k = (team[pid], pos[pid])
        own = ss[pid] if status.get(pid, "a") == "a" else 0.0
        crowd = (tot.get(k, 0.0) - own) / max(slots.get(k, 0.5), 0.5)
        m = cup.get(pid)
        c60, c0, csub = (0.0, 0.0, 0.0) if m is None or pd.isna(m) else (float(m >= 60), float(m == 0), float(0 < m < 60))
        out[pid] = (c60, c0, csub, crowd)
    return out


def minutes_return(events, mins, starts, status_before, next_gw):
    """The three MINUTES_RETURN inputs for one player. events, mins, starts: his finished gameweeks, oldest first.
    status_before(gw): FPL's flag before that gameweek's deadline ("a" = available). A game with no minutes counts as missed
    through injury or a ban if he was flagged before it, or by the next deadline (hurt after the deadline)."""
    ev, mn, st = list(events)[::-1], list(mins)[::-1], list(starts)[::-1]
    hurt = [m == 0 and (status_before(e) != "a" or (e + 1 <= next_gw and status_before(e + 1) != "a")) for e, m in zip(ev, mn)]
    since = hurt.index(True) if True in hurt else 99
    if since > RETURN_GAMES:
        return 0.0, 0.0, 0.0
    out = 0
    for h in hurt[since:]:
        if not h:
            break
        out += 1
    fit = [s > 0 or m >= 60 for h, m, s in zip(hurt, mn, st) if not h]
    back = RETURN_FADE ** since
    return back, back * (sum(fit) / len(fit) if fit else 0.0), back * min(out, RETURN_LONG) / RETURN_LONG


def starting_prices(ds):
    """{player id: price when he was first listed this season}, today's price where that isn't known."""
    out = {int(i): float(c) for i, c in zip(ds.players["id"], ds.players["now_cost"]) if pd.notna(c)}
    sn = getattr(ds, "snaps", None)
    if sn is not None and len(sn) and "now_cost" in sn:
        first = sn[sn["now_cost"].notna()].sort_values("gw").drop_duplicates("id")
        out.update({int(i): float(c) for i, c in zip(first["id"], first["now_cost"])})
    return out


def price_places(ds):
    """{player id: where his starting price puts him in his club's queue for a place}: 0 = the last man in, above 0 =
    behind him (at most 2), below 0 = ahead (at least -1). Players FPL lists as certain to miss out go to the back."""
    p = ds.players
    cost = starting_prices(ds)
    st = p["status"].fillna("a").astype(str) if "status" in p else pd.Series("a", index=p.index)
    ch = pd.to_numeric(p["chance_of_playing_next_round"], errors="coerce") if "chance_of_playing_next_round" in p else pd.Series(np.nan, index=p.index)
    v = p["id"].map(cost).fillna(0.0).where(~(st.isin(["i", "s", "u", "n"]) & (ch.fillna(100) == 0)), 0.0)
    rank = v.groupby([p["team"], p["element_type"]]).rank(ascending=False, method="average")
    k = p["element_type"].map(PRICE_PLACES)
    return dict(zip(p["id"].astype(int), ((rank - k) / k).clip(-1, 2)))


def rested_last(ds):
    """Outfield players who played an hour or more and then, within REST_GAP days, began on the bench and got 30 minutes or fewer:
    the two latest finished matches in the player's record, in different gameweeks (the other inputs add a double gameweek together, so
    after one he already looks like a 90-minute starter and the lift would be wrong). Injured or banned players are taken out by minutes_design."""
    fx = getattr(ds, "fixtures", None)
    if fx is None or "fixture" not in ds.hist:
        return set()
    ko = dict(zip(fx["id"], pd.to_datetime(fx["kickoff"], utc=True)))
    h = ds.hist[["element", "event", "minutes", "starts"]].assign(ko=ds.hist["fixture"].map(ko)).dropna(subset=["ko"]).sort_values("ko", kind="stable")
    last = h.groupby("element").tail(2)
    a = last.groupby("element").agg(n=("event", "nunique"), m0=("minutes", "first"), s0=("starts", "first"), k0=("ko", "first"),
                                    m1=("minutes", "last"), s1=("starts", "last"), k1=("ko", "last"))
    a = a[(a.n == 2) & (a.s0 > 0) & (a.m0 >= 60) & (a.s1 == 0) & (a.m1 <= 30) & (a.k1 - a.k0 <= pd.Timedelta(round(REST_GAP * 24 * 60), unit="min"))]
    return {int(i) for i in a.index}


def rest_later(r, i):
    """r as it stands i weeks on, once part of the "rested" input has worn off. The coming week (i = 0) and everyone else: unchanged."""
    if not r.get("rested") or i < 1:
        return r
    off = (1 - REST_FADE ** i) * r["rested"]
    b1, b60 = (MINUTES_COEF["rest"][k][-1] for k in (0, 1))
    a, b, c = max(0.0, 1 - r["p1"] - r["p60"]), r["p1"] * math.exp(-b1 * off), r["p60"] * math.exp(-b60 * off)
    r = dict(r, p1=b / (a + b + c), p60=c / (a + b + c))
    r["emins"] = expected_minutes(r)
    return r


def minutes_design(ds, last_gw):
    """{player id: feature vector (MINUTES_FEATURES, then whichever extra inputs are switched on)} for the next match."""
    h = ds.hist.groupby(["element", "event"]).agg(mins=("minutes", "sum"), starts=("starts", "sum")).reset_index()
    status = dict(zip(ds.players["id"].astype(int), ds.players.get("status", pd.Series("a", index=ds.players.index)).fillna("a").astype(str)))
    pos = dict(zip(ds.players["id"].astype(int), ds.players["element_type"].astype(int)))
    # the flag one step earlier: the last saved snapshot before the status in use (live runs use the API's status)
    prev_gw = last_gw if getattr(ds, "live_ok", False) else last_gw - 1
    snaps = ds.snaps[ds.snaps["gw"] == prev_gw] if len(ds.snaps) else ds.snaps
    prev = dict(zip(snaps["id"].astype(int), snaps["status"].fillna("a").astype(str))) if len(snaps) else {}
    extras = minutes_extras(ds, h, last_gw, status, pos) if USE_MINUTES_EXTRAS else {}
    flags = {}
    if USE_MINUTES_RETURN and len(ds.snaps):          # a snapshot labelled g is what FPL said before gameweek g + 1
        s_ = ds.snaps[ds.snaps["gw"].notna() & ds.snaps["id"].notna() & (ds.snaps["gw"] < last_gw)]
        flags = dict(zip(zip(s_["id"].astype(int), s_["gw"].astype(int) + 1), s_["status"].fillna("a").astype(str)))
    habit = USE_MINUTES_HABIT and USE_MINUTES_RETURN and USE_MINUTES_PRICE
    rested = rested_last(ds) if habit and USE_MINUTES_REST else set()
    was_regular = getattr(ds, "player_prior", None) or {}         # players with 900+ league minutes last season
    places, early = (price_places(ds), math.exp(-(last_gw - 1) / PRICE_FADE)) if USE_MINUTES_PRICE else ({}, 0.0)
    out = {}
    for pid, g in h.groupby("element"):
        pid = int(pid)
        if pid not in pos:
            continue
        g, now = g.sort_values("event"), status.get(pid, "a")
        more = extras.get(pid, (0.0, 0.0, 0.0, 0.0)) if USE_MINUTES_EXTRAS else ()
        if USE_MINUTES_RETURN:
            more += minutes_return(g["event"].tolist(), g["mins"].tolist(), g["starts"].tolist(),
                                   lambda e, q=pid, n=now: n if e > last_gw else flags.get((q, e), "a"), last_gw + 1)
        hurt = bool(more) and more[-3] >= 1             # he missed the latest match injured or banned: not a rest
        new = habit and not (g["mins"] > 0).any()
        if new and pid not in was_regular:
            more = (*more[:-3], 0.0, 0.0, 0.0)
        if USE_MINUTES_PRICE:
            more += (places.get(pid, 0.0) * early, early)
        if habit:
            more += (float(new and pid not in was_regular) * min(len(g), 10) / 10, float(new and pid in was_regular and pos[pid] != 1))
            if USE_MINUTES_REST:
                more += (float(pid in rested and pos[pid] != 1 and not hurt),)
        x = minutes_features(g, now, prev.get(pid, "a"), pos[pid], more)
        if x is not None:
            out[pid] = x
    return out


def minutes_model(ds, last_gw, coef=None, design=None):
    """{player id: (chance of 1-59 minutes, chance of 60+)} for the next match, if he's available. design: minutes_design's
    answer, if you already have it."""
    if not USE_MINUTES_MODEL or not len(ds.hist):
        return {}
    if USE_MINUTES_EXTRAS and (USE_MINUTES_RETURN or USE_MINUTES_PRICE) and coef is None:
        raise ValueError("MINUTES_COEF_EXTRAS was fitted without the return and price inputs: refit before using them together")
    which = {(0, 0): "none", (1, 0): "return", (0, 1): "price", (1, 1): "both"}[int(USE_MINUTES_RETURN), int(USE_MINUTES_PRICE)]
    which = ("rest" if USE_MINUTES_REST else "habit") if which == "both" and USE_MINUTES_HABIT else which
    B = np.array(coef or (MINUTES_COEF_EXTRAS if USE_MINUTES_EXTRAS else MINUTES_COEF[which]))
    out = {}
    for pid, x in (minutes_design(ds, last_gw) if design is None else design).items():
        z = np.array([0.0, x @ B[0], x @ B[1]])
        z = np.exp(z - z.max())
        p = z / z.sum()
        out[pid] = (float(p[1]), float(p[2]))
    return out


def own_record_weight(price):
    """How far a player is judged on his own goal and bonus record, not the calmer rates: 0 below the first of OWN_RECORD_PRICE
    (his starting price this season), 1 from the second."""
    if not OWN_RECORD_PRICE or price is None:
        return 0.0
    lo, hi = OWN_RECORD_PRICE
    return min(1.0, max(0.0, (price - lo) / (hi - lo)))


def player_model(ds, tm):
    hist, shots, players = ds.hist, ds.shots, ds.players
    last_gw = tm["last_gw"]
    fx = ds.fixtures.set_index("id")
    team_xg = {}
    for r in ds.fixtures[ds.fixtures["finished"]].itertuples():
        team_xg[(r.id, r.team_h)], team_xg[(r.id, r.team_a)] = r.xg_h, r.xg_a
    pos_of = dict(zip(players["id"], players["element_type"]))

    # league-average shot style by position, used as a prior for each player
    np_shots = shots[~shots["pen"]].copy()
    np_shots["pos"] = np_shots["player"].map(pos_of)
    pos_style = {}
    for pos in (1, 2, 3, 4):
        s = np_shots[np_shots["pos"] == pos]
        tot = s["xg"].sum() or 1.0
        pos_style[pos] = {c: (s.loc[cat_mask(s, c), "xg"].sum() / tot) for c in CATS}
    by_player = {pid: g for pid, g in np_shots.groupby("player")}
    on_t = shots[shots["xgot"].notna()]
    placement = (on_t["xgot"] - on_t["xg"]).groupby(on_t["player"]).sum().to_dict()
    pen_xg = shots[shots["pen"]].groupby("player")["xg"].sum().to_dict()
    pen_pf = shots[shots["pen"]].groupby(["player", "fixture"])["xg"].sum().to_dict()      # penalty xG by player and match
    pen_tf = shots[shots["pen"]].groupby(["fixture", "team"])["xg"].sum().to_dict()        # penalty xG by team and match

    mx = minutes_design(ds, last_gw) if USE_MINUTES_MODEL and len(ds.hist) else {}
    mm = minutes_model(ds, last_gw, design=mx)
    resting = USE_MINUTES_REST and USE_MINUTES_HABIT and USE_MINUTES_RETURN and USE_MINUTES_PRICE
    has_shots = CALM_GOALS and all(c in hist and hist[c].sum() > 0 for c in ("total_shots", "touches_opposition_box"))
    first_price = starting_prices(ds) if OWN_RECORD_PRICE and (CALM_GOALS or CALM_BONUS) and "now_cost" in players else {}
    rates = {}
    for pid, g in hist.groupby("element"):
        pos = pos_of.get(pid)
        if pos is None:
            continue
        w = DECAY ** (last_gw - g["event"])
        mins = g["minutes"]
        txg = np.array([team_xg.get((f, t), 0.0) - pen_tf.get((f, t), 0.0) for f, t in zip(g.fixture, g.team)], dtype=float)
        pxg = np.array([pen_pf.get((pid, f), 0.0) for f in g.fixture], dtype=float)
        np_xg_match = np.maximum(0.0, g.xg.to_numpy() - pxg)       # open-play and set-piece xG, penalties removed
        oxg = np.array([team_xg.get((f, o), 0.0) for f, o in zip(g.fixture, g.opp)], dtype=float)
        on = np.nan_to_num(txg) * mins / 90
        pp = (getattr(ds, "player_prior", {}) or {}).get(pid)
        prior_g = pp["share_g"] if pp else SHARE_PRIOR["g"][pos]
        prior_a = pp["share_a"] if pp else SHARE_PRIOR["a"][pos]
        threat = float((w * np_xg_match).sum())
        share_own = share_g = _shrink(threat, (w * on).sum(), prior_g, SHARE_PRIOR_WEIGHT)     # next season starts from his own figure (build_priors)
        if CALM_GOALS:
            if has_shots and pos in XG_PER["shots"]:
                threat = ((1 - sum(GOAL_EVIDENCE.values())) * threat
                          + GOAL_EVIDENCE["shots"] * XG_PER["shots"][pos] * float((w * g.total_shots.fillna(0)).sum())
                          + GOAL_EVIDENCE["box"] * XG_PER["box"][pos] * float((w * g.touches_opposition_box.fillna(0)).sum()))
            share_g = _shrink(threat, (w * on).sum(), prior_g, GOAL_PRIOR_WEIGHT)
        share_a = _shrink((w * g.xa).sum(), (w * on).sum(), prior_a, SHARE_PRIOR_WEIGHT)

        full = g[mins >= 60]
        if pos in DEFCON_THRESHOLD and len(full):
            hits = int((full.defensive_contribution >= DEFCON_THRESHOLD[pos]).sum())
            dc_hit = _shrink(hits, len(full), pp["dc_hit"] if pp and pp.get("dc_hit") is not None else DEFCON_PRIOR[pos], 3)
            dc90 = full.defensive_contribution.sum() / full.minutes.sum() * 90
        else:
            hits, dc_hit, dc90 = 0, DEFCON_PRIOR.get(pos, 0.0), 0.0
        dc_rate = defcon_rate(pos, g, w_age=last_gw - g["event"], gen=tm["gen"], prior=pp)
        tot_m = float((w * mins).sum())
        b_prior = pp["bonus90"] if pp else BONUS_PRIOR[pos]
        bonus_own = bonus90 = _shrink((w * g.bonus).sum() * 90, tot_m, b_prior, 450) if tot_m else b_prior
        if CALM_BONUS:
            c0, cg, ca = BONUS_FROM_SHARES[pos]
            start = (1 - BONUS_SHARE_PART) * b_prior + BONUS_SHARE_PART * max(0.0, c0 + cg * share_g + ca * share_a)
            bonus90 = _shrink((w * g.bonus).sum() * 90, tot_m, start, BONUS_PRIOR_MINS)
        own = own_record_weight(first_price.get(pid))
        if own:
            share_g += own * (share_own - share_g)
            bonus90 += own * (bonus_own - bonus90)
        yc90 = _shrink((w * g.yellow_cards).sum() * 90, tot_m, 0.12, 450) if tot_m else 0.12
        save_ratio = _shrink((w * g.saves).sum(), (w * np.nan_to_num(oxg) * mins / 90).sum(), 2.6, 3) if pos == 1 else 0.0

        m60 = own_minutes(pos, mins, pp)
        recent = g.tail(len(MINUTE_WEIGHTS)).iloc[::-1]
        mw = np.array(MINUTE_WEIGHTS[: len(recent)])
        rm = recent["minutes"].to_numpy()
        emins = float((mw * rm).sum() / mw.sum()) if len(rm) else 0.0
        p60 = float((mw * (rm >= 60)).sum() / mw.sum()) if len(rm) else 0.0
        p1 = float((mw * ((rm > 0) & (rm < 60))).sum() / mw.sum()) if len(rm) else 0.0
        if pid in mm:
            p1, p60 = mm[pid]
            emins = expected_minutes(dict(p60=p60, p1=p1, m60=m60))

        # shot style profile (non-penalty xG by category), shrunk to the position average
        ps = by_player.get(pid)
        np_xg = float(ps["xg"].sum()) if ps is not None else 0.0
        profile = {}
        for c in CATS:
            own = float(ps.loc[cat_mask(ps, c), "xg"].sum()) if ps is not None else 0.0
            base_c = pp["profile"][c] if pp and pp.get("profile") else pos_style[pos][c]
            weight = PROFILE_PRIOR_XG * (3 if pp and pp.get("profile") else 1)
            profile[c] = (own + base_c * weight) / (np_xg + weight)

        m_total = float(mins.sum())
        per90 = lambda v: float(v) / m_total * 90 if m_total else 0.0
        last4 = g[mins > 0].tail(4)
        l4m = float(last4.minutes.sum())
        rates[pid] = dict(rested=float(mx[pid][-1]) if resting and pid in mx else 0.0,
            pos=pos, share_g=share_g, share_a=share_a, dc_hit=dc_hit, dc90=dc90, dc_hits=hits, dc_games=len(full),
            dc_rate=dc_rate, dc_n=float(g.defensive_contribution.sum()), dc_90s=float(mins.sum()) / 90,
            bonus90=bonus90, bonus_own=bonus_own, share_own=share_own, yc90=yc90, save_ratio=save_ratio, emins=emins, p60=p60, p1=p1, m60=m60, n60=int((mins >= 60).sum()),
            own60=float(mins[mins >= 60].clip(upper=90).mean()) if (mins >= 60).any() else 0.0, profile=profile,
            np_xg=np_xg, pen_xg=float(pen_xg.get(pid, 0.0)),
            season=dict(
                mins=int(m_total), apps=int((mins > 0).sum()), starts=int(g.starts.sum()), games=int(len(g)),
                goals=int(g.goals_scored.sum()), assists=int(g.assists.sum()), pts=int(g.event_points.sum()),
                xg90=per90(g.xg.sum()), xa90=per90(g.xa.sum()), npxg90=per90(np_xg),
                xg_total=float(g.xg.sum()), xa_total=float(g.xa.sum()), xgot_total=float(g.xgot.sum()),
                gp_total=float(g.goals_prevented.sum()), pens_scored=int(g.penalties_scored.sum()),
                place=float(placement.get(pid, 0.0)),
                shots90=per90(g.total_shots.sum()), box90=per90(g.touches_opposition_box.sum()),
                aerial90=per90(g.aerial_duels_won.sum()), crosses90=per90(g.accurate_crosses.sum()),
                chances90=per90(g.chances_created.sum()), dc90=dc90,
                xgi90_last4=float((last4.xg.sum() + last4.xa.sum()) / l4m * 90) if l4m >= 180 else None,
            ),
        )
    return rates


def cat_mask(s, c):
    if c in ZONES:
        return s["zone"].eq(c)
    if c == "head":
        return s["head"]
    return s["sit"].eq(c)


def percentiles(rates, keys):
    out = {pid: {} for pid in rates}
    for pos in (1, 2, 3, 4):
        pool = [pid for pid, r in rates.items() if r["pos"] == pos and r["season"]["mins"] >= MIN_MINS_FOR_RANKS]
        for k in keys:
            vals = sorted((rates[p]["season"].get(k) or 0.0) if k != "share_g" else rates[p]["share_g"] for p in pool)
            n = len(vals)
            for pid, r in rates.items():
                if r["pos"] != pos or n == 0:
                    continue
                v = r["share_g"] if k == "share_g" else (r["season"].get(k) or 0.0)
                below = int(np.searchsorted(vals, v, side="left"))
                rank = n - int(np.searchsorted(vals, v, side="right")) + 1
                out[pid][k] = dict(p=round(100 * below / max(1, n - 1)) if n > 1 else 50, rank=rank, of=n,
                                   ranked=r["season"]["mins"] >= MIN_MINS_FOR_RANKS)
    return out


# ============================================================ projection
def news_date(news, words, near):
    """The date after `words` in FPL's news ("Suspended until 2 Jan"), in the year closest to `near`. None if there isn't one."""
    m = re.search(rf"{words} (\d{{1,2}}) ([A-Z][a-z]{{2}})", news)
    if not m:
        return None
    for y in (near.year, near.year + 1, near.year - 1):
        try:
            d = dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {y}", "%d %b %Y")
        except ValueError:
            continue
        if -60 <= (d - near).days <= 300:
            return d.date()
    return None


def fpl_chance(p):
    """FPL's own chance for a doubt (75, 50 or 25%), to show beside his name: what we count is FLAG_CHANCE. None if he isn't one."""
    c = p.get("chance_of_playing_next_round")
    return None if str(p.get("status")) != "d" or c is None or pd.isna(c) else round(float(c) / 100, 2)


def availability(p, gw_dates, gws, club_days=None, flags=None, back=None, today=None):
    """Chance he's available for each gameweek. club_days: {gameweek: [dates of his club's matches]}, so a suspension
    ends on his own club's calendar, not on the gameweek's first kick-off. flags: the chance to use behind each of FPL's
    doubts (FLAG_CHANCE, for our projections); without it, FPL's own figure. back: how soon the injured and
    doubtful return in the weeks after (RETURN_SHARE); without it, 25 points a week, or 85% from FPL's date.
    today: the date of the run (without it, the coming match's, as at the deadline), to see whether FPL's date has come."""
    status = str(p.get("status", "a"))
    chance = p.get("chance_of_playing_next_round")
    chance = 1.0 if chance is None or pd.isna(chance) else float(chance) / 100
    if status == "u":
        return [0.0] * len(gws)
    if status == "a":
        # an available player is fully available: FPL leaves the chance blank for them, but some saved snapshots
        # record that blank as 0, which made backtests think nobody would play
        return [1.0] * len(gws)
    if flags and status == "d":
        chance = flags.get(round(100 * chance), chance)
    news = _text(p.get("news"))
    if status == "n":
        # At the club but not available: usually a loan player facing his parent club, sometimes away with his country.
        # Out this week, then back on the date FPL gives; without a date, out for every week shown, as before.
        ret = news_date(news, "[Ee]xpected back", min(gw_dates.values())) if gw_dates else None
        ok = 1.0 if re.search(r"parent club", news, re.I) else 0.85
        return [0.0] + [ok if ret and gw_dates.get(g) and gw_dates[g].date() >= ret else 0.0 for g in gws[1:]]
    if status == "s":
        # Out for the coming gameweek and for every club match before the date FPL gives ("Suspended until 2 Jan");
        # he can play on the day itself. Both seasons: 43 player-weeks of a longer ban that used to be projected as
        # fully available, and nobody played.
        free = news_date(news, "[Uu]ntil", min(gw_dates.values())) if gw_dates else None
        out = [0.0]
        for g in gws[1:]:
            days = (club_days or {}).get(g) or ([gw_dates[g].date()] if gw_dates.get(g) else [])
            out.append(sum(d >= free for d in days) / len(days) if free and days else 1.0)
        return out
    ret = news_date(news, "[Ee]xpected back", min(gw_dates.values())) if gw_dates else None
    later = (back or {}).get("unknown" if status == "i" else round(100 * fpl_chance(p)) if fpl_chance(p) is not None else None)
    if back and ret and (status == "i" or not later):
        first = gw_dates[gws[0]].date() if gw_dates.get(gws[0]) is not None else None
        late = first is not None and ret <= min(first, today or first)      # the date has come and he's still listed as injured
        since = first if late else ret                                       # then the weeks after count from the coming match
        out = [0.0 if first is None or first < ret else back["due"] if late else [v for d, v in back["date"] if (first - ret).days >= d][-1]]
        for g in gws[1:]:
            days = (club_days or {}).get(g) or ([gw_dates[g].date()] if gw_dates.get(g) else [])
            out.append(sum([v for d, v in back["date"] if (x - since).days >= d][-1] for x in days) / len(days) if days else 0.0)
        return out
    if later:
        # never lower than the coming week's own chance
        return [chance if not ret else 0.0 if gw_dates.get(gws[0]) is None or gw_dates[gws[0]].date() < ret else back["due"]] + [
            max(chance, later[min(i, len(later) - 1)]) for i in range(len(gws) - 1)]
    if ret:
        return [0.0 if gw_dates.get(g) is None or gw_dates[g].date() < ret else 0.85 for g in gws]
    ramp = [chance]
    for _ in range(len(gws) - 1):
        ramp.append(min(1.0, ramp[-1] + 0.25))
    return ramp


def e_floor_div(lam, d):
    if lam <= 0:
        return 0.0
    total, pk = 0.0, math.exp(-lam)
    for k in range(30):
        if k:
            pk *= lam / k
        total += (k // d) * pk
    return total


def style_factor(profile, opp_prof):
    """How well a player's shot style fits what the opponent concedes, relative to their overall level."""
    if not profile or not opp_prof:
        return 1.0, []
    zone = sum(profile[c] * opp_prof[c]["idx"] for c in ZONES) / max(1e-6, sum(profile[c] for c in ZONES))
    zone_avg = sum(opp_prof[c]["pm"] for c in ZONES)
    league_zone = sum(opp_prof[c]["pm"] / opp_prof[c]["idx"] for c in ZONES if opp_prof[c]["idx"])
    overall = zone_avg / league_zone if league_zone else 1.0
    head = 1 + profile["head"] * (opp_prof["head"]["idx"] / overall - 1)
    sp = 1 + profile["setpiece"] * (opp_prof["setpiece"]["idx"] / overall - 1)
    fast = 1 + profile["fast"] * (opp_prof["fast"]["idx"] / overall - 1)
    raw = (zone / overall) * head * sp * fast
    f = 1 + STYLE_WEIGHT * (raw - 1)
    f = min(STYLE_CAP[1], max(STYLE_CAP[0], f))
    drivers = []
    for c in CATS:
        share = profile[c]
        if share >= 0.12:
            drivers.append((share * (opp_prof[c]["idx"] / overall - 1), c))
    drivers.sort()
    return f, drivers


# FPL gives more assists than xA suggests (rebounds, won penalties, deflections), forwards most of all: FPL assists for
# each projected assist, two seasons pooled. The simulations (chances of 10+ and of a blank) use it for every position,
# expected points only for the positions in ASSIST_FACTOR_IN_POINTS (an empty set switches it off).
# Forwards were projected 0.15 points a game too low over three seasons, about half of it these assists. Tested on 2024/25,
# 2025/26 and 2026/27 to GW16 with the factor fitted on the other two seasons each time (1.48, 1.39, 1.42), same player rows:
#   forwards' squared error  -0.026 (se 0.017), -0.010 (0.011), -0.030 (0.015); together -0.019 (0.009)
#   forwards' bias           -0.14 to -0.06, -0.13 to -0.07, -0.23 to -0.16; projected 2+: -0.24 to -0.15 together
#   forwards' average error  +0.03 in every season (low forecasts suit average error); everyone +0.003
# Checked again separately. The gain is all in forwards projected 2 to 4 (squared error -0.063, se 0.015). Those projected
# 4+ get no better (+0.059, se 0.051; bias +0.14 to +0.26, se 0.16): their assists were too low as well, but something else in
# their forecast is too high. Weeks 2 to 6 get worse as they stand (+0.023, se 0.011), because every position runs high there
# (everyone is projected as if fit); scaled by what the other positions deliver, slightly better (-0.013, se 0.010). Watch both.
# Captain pick changed in 2 of 83 weeks and the best XI's points didn't move (+0.3 a week, se 0.3). Midfielders (about 1.10)
# gained too little to tell from noise and defenders got worse, so they stay out. An earlier planner replay with every
# position's factor was mixed (-6.5 points a team, se 4.5, over 13 weeks; +9.9, se 9.8, over 35); not repeated for forwards alone.
# Also tried and left out: a finishing factor from goals against xG (worse in two of three seasons), bonus tied to xG
# (worse in two of three), and higher starting values for forwards' goal share and bonus (within noise).
ASSIST_FACTOR = {1: 1.0, 2: 1.07, 3: 1.10, 4: 1.43}
# DECISION (24 Dec 2026): built and tested, OFF. The coming-week gain is small and only for forwards projected 2 to 4; weeks 2 to
# 6 (which drive the planner) got worse, with bookmakers' odds in, as live, the top ten picks were worth 0.13 points less each
# (se 0.05), and picked teams gained nothing. Look again when what makes the 4+ forecasts too high has been found.
ASSIST_FACTOR_IN_POINTS = set()
# When the first-choice penalty taker is out or off the pitch, the next on FPL's list takes them. Before model 2026.12-c
# nobody got them. It hands out 21 penalty xG over GW4 to GW16 instead of 13 (23 were taken). Squared error fell, within
# noise (-0.0036 se 0.0047; -0.0090 se 0.0050), and average error rose (+0.002; +0.006): it's here because it fixes a mistake.
PEN_PASS_DOWN = True


def pen_weight(r):
    """The chance a penalty is his while he's on the pitch: 1 for the first choice, for the others the chance that everyone
    above them is off it."""
    return r["pen_w"] if PEN_PASS_DOWN and "pen_w" in r else float(bool(r.get("taker")))


def penalty_shares(players, rates, avs, n, hand=None):
    """Who takes the penalties in each gameweek, from that week's availability (so they return to the first choice when he
    does). Each taker on FPL's list gets them for the time those above him are expected to be off the pitch; whatever is left
    is split among team-mates by their share of team xG. Returns {player id: [weight per gameweek]}."""
    hand = hand or {}

    def on_pitch(pid, r, i):
        if i == 0 and pid in hand:                          # minutes checked by hand, this gameweek only
            return min(1.0, hand[pid]["m"] / 90)
        em, se = r["emins"], r.get("season") or {}
        if avs[pid][0] < 0.5 < avs[pid][i] and se.get("starts", 0) >= 5:
            # his expected minutes are low only because he's been out: once he's back, assume his usual minutes a game
            em = max(em, min(87.0, se["mins"] / max(1, se["apps"])))
        return min(1.0, em * avs[pid][i] / 90)

    teams = {}
    for p in players:
        r = rates.get(int(p["id"]))
        if r:
            o = p.get("penalties_order")
            teams.setdefault(int(p["team"]), []).append((99 if o is None or pd.isna(o) else int(o), int(p["id"]), r))
    out = {}
    for sq in teams.values():
        listed = sorted((x for x in sq if x[0] < 99), key=lambda x: x[:2])
        others = [x for x in sq if x[0] == 99 and x[2]["pos"] != 1]
        for i in range(n):
            left = 1.0
            for _, pid, r in listed:
                out.setdefault(pid, []).append(left)
                left *= 1 - on_pitch(pid, r, i)
            on = lambda pid, r: hand[pid]["m"] if i == 0 and pid in hand else r["emins"] * avs[pid][i]
            tot = sum(r["share_g"] * on(pid, r) / 90 for _, pid, r in others)
            for _, pid, r in others:
                out.setdefault(pid, []).append(min(1.0, left * r["share_g"] / tot) if tot > 0 else 0.0)
    return out


def fixture_points(r, lam_for, lam_against, gen, avail, style=1.0, extra_xg=0.0, home=None):
    pos = r["pos"]
    p60, p1 = r["p60"] * avail, r["p1"] * avail
    mf = r["emins"] * avail / 90
    pen_team = r.get("pen_rate", 0.0) * min(1.6, lam_for / 1.35)        # the team's expected penalty xG in this match
    lam_np = max(0.05, lam_for - pen_team)
    xg_pen = (pen_team + extra_xg) * mf * pen_weight(r)
    xg_np = r["share_g"] * lam_np * mf * style
    xg = xg_np + xg_pen
    xa = r["share_a"] * lam_for * mf
    af = ASSIST_FACTOR[pos] if pos in ASSIST_FACTOR_IN_POINTS else 1.0
    cs_prob = math.exp(-lam_against)
    pts = {
        "app": 2 * p60 + p1, "goals": GOAL[pos] * xg_np, "pens": GOAL[pos] * xg_pen, "assists": ASSIST * xa * af,
        "cs": CLEAN_SHEET[pos] * p60 * cs_prob,
        "gc": -p60 * e_floor_div(lam_against, 2) if pos in (1, 2) else 0.0,
        "saves": p60 * e_floor_div(r["save_ratio"] * lam_against, 3) if pos == 1 else 0.0,
        "cards": -r["yc90"] * mf,
    }
    dc_p, dc_exp = 0.0, r["dc90"] * gen
    if USE_DEFCON_COUNTS and pos in DEFCON_THRESHOLD and "dc_rate" in r:
        dc_exp = defcon_actions(r["dc_rate"], gen, lam_against, home)
        dc_p = defcon_chance(pos, dc_exp)
    elif pos in DEFCON_THRESHOLD and r["dc_hit"] > 0:
        odds = r["dc_hit"] / max(1e-6, 1 - r["dc_hit"]) * gen ** 2
        dc_p = odds / (1 + odds)
    pts["defcon"] = DEFCON_POINTS * p60 * dc_p
    detail = dict(xg=xg, xa=xa, cs=cs_prob, dc_p=dc_p * avail, dc_cond=dc_p, dc_proj=dc_exp * mf,
                  ret=1 - math.exp(-(xg + xa * af)), lf=lam_for, la=lam_against, style=style, pen_extra=extra_xg * mf * pen_weight(r),
                  xg_np=xg_np, xg_pen=xg_pen, lam_np=lam_np)
    return pts, detail


def defcon_rate(pos, g, w_age, gen, prior=None):
    """Defensive actions per 90 against an average opponent. g: his rows this season; w_age: gameweeks since each one;
    gen: how much defending each team makes opponents do (1 = average); prior: last season's dc_n and dc_90s, if any."""
    if pos not in DEFCON_THRESHOLD:
        return 0.0
    f = DEFCON_FIT
    n, m = (prior or {}).get("dc_n") or 0.0, (prior or {}).get("dc_90s") or 0.0
    start = (n + f["last"] * f["rate"][pos]) / (m + f["last"])
    if g is None or not len(g):
        return start
    w = f["recent"] ** np.asarray(w_age, float)
    ease = np.array([gen.get(o, 1.0) for o in g.opp], float) ** f["opp"]
    return float(((w * g.defensive_contribution.to_numpy(float) / ease).sum() + f["own"] * start)
                 / ((w * g.minutes.to_numpy(float) / 90).sum() + f["own"]))


def defcon_actions(rate, gen, lam_against, home=None):
    """Actions per 90 in this match: more against teams who force defending, when more goals are expected, and away."""
    f = DEFCON_FIT
    side = 0.0 if home is None else 0.5 if home else -0.5
    return rate * gen ** f["opp"] * math.exp(f["goals"] * (lam_against - 1.35) + f["home"] * side)


def defcon_chance(pos, actions):
    """Chance of reaching the bar in a match he plays 60+ minutes of, from his expected actions per 90 there."""
    if pos not in DEFCON_THRESHOLD or actions <= 0:
        return 0.0
    k, mu = DEFCON_FIT["spread"], actions * DEFCON_MINUTES[pos]
    q = mu / (mu + k)
    term = below = (1 - q) ** k
    for i in range(1, DEFCON_THRESHOLD[pos]):
        term *= q * (k + i - 1) / i
        below += term
    return max(0.0, 1 - below)


def default_rates(pos):
    return dict(pos=pos, share_g=SHARE_PRIOR["g"][pos], share_a=SHARE_PRIOR["a"][pos], dc_hit=DEFCON_PRIOR[pos],
                dc_rate=DEFCON_FIT["rate"].get(pos, 0.0), dc90=0.0, dc_hits=0, dc_games=0, bonus90=BONUS_PRIOR[pos], yc90=0.12, save_ratio=2.6, emins=0.0,
                p60=0.0, p1=0.0, profile=None, np_xg=0.0, pen_xg=0.0, season=None)


MODEL_VERSION = "2027.01-b"   # bump when the projection model changes (not for app-only changes)
CARD_BANS = True
# Premier League booking bans (2026/27): five league yellows within a club's first 19 league matches = one-match
# ban; ten up to and including match 32 = two-match ban. Served in the next league match(es); cup cards don't count.
CARD_RULES = [(5, 19, 1), (10, 32, 2)]
# Players close to a ban get booked about half as often as their booking rate suggests (more careful, and part of a
# high early rate is luck). Fitted on 2025/26: of 35 players on four yellows by GW15, 57% were banned by GW19
# against 77% predicted at the full rate; the best scale was 0.45-0.55 across three such groups.
CARD_RISK_SCALE = 0.5


def ban_chances(yc, yc90, emins_by_fixture, match_nos, risk_slots=None):
    """Chance he's available (not serving a booking ban) for each upcoming league fixture, and the chance a ban
    starts within these fixtures. yc: league yellows so far; yc90: booking rate per 90; emins_by_fixture: expected
    minutes per fixture; match_nos: the club's league match number for each fixture."""
    if not CARD_BANS or not any(yc < n for n, _, _ in CARD_RULES):
        return [1.0] * len(match_nos), 0.0, None
    nxt = next(((n, by, ban) for n, by, ban in CARD_RULES if yc < n), None)
    if nxt and match_nos and match_nos[0] > nxt[1]:
        nxt = next(((n, by, ban) for n, by, ban in CARD_RULES if yc < n and match_nos[0] <= by), None)
    state = {(int(yc), 0): 1.0}
    avail, started = [], 0.0
    for idx, (em, m) in enumerate(zip(emins_by_fixture, match_nos)):
        avail.append(sum(p for (y, b), p in state.items() if b == 0))
        counting = risk_slots is None or idx < risk_slots
        q = 1 - math.exp(-CARD_RISK_SCALE * max(0.0, yc90) * max(0.0, em) / 90)
        new = {}
        for (y, b), p in state.items():
            if b > 0:
                new[(y, b - 1)] = new.get((y, b - 1), 0.0) + p
                continue
            ban = next((bn for n, by, bn in CARD_RULES if y + 1 == n and m <= by), 0)
            if counting and nxt and y + 1 == nxt[0] and ban:   # the next threshold only, within the shown weeks
                started += p * q
            new[(min(y + 1, 20), ban)] = new.get((min(y + 1, 20), ban), 0.0) + p * q
            new[(y, 0)] = new.get((y, 0), 0.0) + p * (1 - q)
        state = new
    info = dict(y=int(yc), need=nxt[0], by=nxt[1], ban=nxt[2], left=max(0, nxt[1] - (match_nos[0] - 1)) if match_nos else 0,
                risk=round(started, 3)) if nxt else None
    return avail, started, info


def upcoming_dates(ds, gws):
    """First kick-off of each upcoming gameweek (naive datetimes), as project() uses for availability."""
    fx = ds.fixtures
    up = fx[(fx["event"].isin(gws)) & ~fx["finished"]]
    return {g: up.loc[up.event == g, "kickoff"].min().to_pydatetime().replace(tzinfo=None)
            for g in gws if (up.event == g).any() and up.loc[up.event == g, "kickoff"].notna().any()}


def project(ds, tm, rates, prof, gws, keep_detail=True, rot=None, simulate_gws=False, hand=None):
    """hand: minutes checked by hand (minutes_check.standing). For the first gameweek only, they stand in for the model's minutes,
    the rotation factor and FPL's chance of playing (hand_blend has already mixed the answer with those); what comes back as `r`, `av` and the rotation factor stays the model's."""
    hand = hand or {}
    rot = rot or {"fixture": {}, "player": {}}
    rng = np.random.default_rng(2026)
    fx = ds.fixtures
    upcoming = fx[(fx["event"].isin(gws)) & ~fx["finished"]]
    gw_dates = {g: upcoming.loc[upcoming.event == g, "kickoff"].min().to_pydatetime().replace(tzinfo=None)
                for g in gws if (upcoming.event == g).any() and upcoming.loc[upcoming.event == g, "kickoff"].notna().any()}
    by_team = {g: {} for g in gws}
    club_days = {}
    for r in upcoming[upcoming["kickoff"].notna()].itertuples():
        for t_ in (r.team_h, r.team_a):
            club_days.setdefault(int(t_), {}).setdefault(r.event, []).append(r.kickoff.date())
    # each club's league match number for every upcoming fixture, for the booking-ban rules
    played = {}
    for r in fx[fx["finished"]].itertuples():
        played[r.team_h] = played.get(r.team_h, 0) + 1
        played[r.team_a] = played.get(r.team_a, 0) + 1
    order = {}
    for r in fx[~fx["finished"]].sort_values(["kickoff", "event"], na_position="last").itertuples():
        for t_ in (r.team_h, r.team_a):
            order[t_] = order.get(t_, 0) + 1
            order[(t_, r.id)] = played.get(t_, 0) + order[t_]
    yellows = ds.hist.groupby("element")["yellow_cards"].sum().to_dict() if "yellow_cards" in ds.hist else {}
    fx_id = {}
    for r in upcoming.itertuples():
        fx_id.setdefault((r.event, r.team_h), []).append(r.id)
        fx_id.setdefault((r.event, r.team_a), []).append(r.id)
    for r in upcoming.sort_values("kickoff").itertuples():
        lh, la = blended_lambdas(tm, r.team_h, r.team_a, gw=r.event)
        by_team[r.event].setdefault(r.team_h, []).append((r.team_a, True, lh, la))
        by_team[r.event].setdefault(r.team_a, []).append((r.team_h, False, la, lh))
    mu = (tm["mu_h"] + tm["mu_a"]) / 2
    out = []
    squad = ds.players.to_dict("records")
    avs = {int(p["id"]): availability(p, gw_dates, gws, club_days.get(int(p["team"])), FLAG_CHANCE if USE_FLAG_CHANCE else None,
                                          RETURN_SHARE if USE_RETURN_SHARE else None, pd.Timestamp.now().date()) for p in squad}
    pen_w = penalty_shares(squad, rates, avs, len(gws), hand) if PEN_PASS_DOWN else {}
    for p in squad:
        pid, team, pos = int(p["id"]), int(p["team"]), int(p["element_type"])
        r = rates.get(pid) or default_rates(pos)
        if str(p.get("status")) == "u" and r["season"] is None:
            continue
        po = p.get("penalties_order")
        r = dict(r, taker=po is not None and not pd.isna(po) and int(po) == 1, pen_rate=tm.get("pen", {}).get(team, 0.0))
        av, pw, by_hand = avs[pid], pen_w.get(pid), hand.get(pid)
        used = [1.0, *av[1:]] if by_hand else av            # the answer already says whether he plays
        if pw:
            r["pen_w"] = pw[0]
        nxt_r = r0 = r
        ep, nxt, sims, rot_notes, epf = [], None, [], [], []
        comp6 = {}
        rf = dict(r, p60=1.0, p1=0.0, emins=88.0)      # the same player if he starts and plays 88 minutes
        # booking-ban risk, fixture by fixture
        slots = [(i, g, k) for i, g in enumerate(gws) for k in range(len(by_team[g].get(team, [])))]
        mnos = [order.get((team, (fx_id.get((g, team)) or [None])[min(k, len(fx_id.get((g, team)) or [None]) - 1)]), 0) or 99 for i, g, k in slots]
        b_av, _, cards = ban_chances(yellows.get(pid, 0), r["yc90"], [by_hand["m"] if by_hand and i == 0 else r["emins"] * av[i] for i, g, k in slots], mnos,
                                     risk_slots=sum(1 for i, g, k in slots if i < HORIZON))
        ban_av = {(i, k): v for (i, g, k), v in zip(slots, b_av)}
        for i, g in enumerate(gws):
            r = rest_later(r0, i)
            if pw:
                r, rf = dict(r, pen_w=pw[i]), dict(rf, pen_w=pw[i])
            fixed = by_hand if i == 0 else None
            neutral, _ = fixture_points(r, mu, mu, 1.0, 1.0)
            neutral_ret = full_ret = sum(v for k, v in neutral.items() if k not in ("app", "cards", "gc")) or 1e-6
            if fixed:
                r_hand = dict(r, p60=fixed["p60"], p1=fixed["p1"], emins=float(fixed["m"]))
                neutral, _ = fixture_points(r_hand, mu, mu, 1.0, 1.0)
                neutral_ret = sum(v for k, v in neutral.items() if k not in ("app", "cards", "gc")) or 1e-6
            total, total_full = 0.0, 0.0
            sim_total = np.zeros(SIM_N) if simulate_gws else None
            for k_fx, (opp, home, lf, la) in enumerate(by_team[g].get(team, [])):
                cong = rot["fixture"].get((team, g, opp))
                f_rot, note = rotation_factor(rot["player"].get(pid), cong, r)
                rr = dict(r, p60=min(0.97, r["p60"] * f_rot), emins=min(87.0, r["emins"] * f_rot)) if f_rot > 1.001 else r if f_rot >= 0.999 else dict(r, p60=r["p60"] * f_rot,
                                                   p1=min(1.0, r["p1"] + r["p60"] * (1 - f_rot) * 0.5),
                                                   emins=r["emins"] * (f_rot + (1 - f_rot) * 0.3))
                if fixed:
                    rr = r_hand
                if note and i == 0:
                    rot_notes.append(note)
                sf, drivers = style_factor(r["profile"], prof.get(opp, {}).get("def"))
                ref = tm.get("refs", {}).get((team, opp) if home else (opp, team))
                extra = 0.0
                if ref and ref.get("league") and pen_weight(r) > 0:
                    extra = (ref["pens"] - ref["league"]) * lf / max(lf + la, 1e-6) * PEN_XG
                pts, det = fixture_points(rr, lf, la, tm["gen"][opp], used[i], sf, extra, home)
                ret = sum(v for k, v in pts.items() if k not in ("app", "cards", "gc"))
                quality = min(1.6, max(0.5, ret / (neutral_ret * max(used[i], 1e-6))))
                pts["bonus"] = rr["bonus90"] * rr["emins"] * used[i] / 90 * quality
                if USE_AVAIL_DECAY and i >= 1:   # injuries, bans, rotation and dropped players add up the further ahead you look
                    fa = max(AVAIL_FLOOR, 1 - AVAIL_DECAY.get(pos, 0.04) * min(i, 5))
                    pts = {k_: v_ * fa for k_, v_ in pts.items()}
                bf = ban_av.get((i, k_fx), 1.0)
                if bf < 0.999:   # chance he's serving a booking ban for this match
                    pts = {k_: v_ * bf for k_, v_ in pts.items()}
                total += sum(pts.values())
                if i < HORIZON:
                    for k_, v_ in pts.items():
                        comp6[k_] = comp6.get(k_, 0.0) + v_
                    pf, _ = fixture_points(rf, lf, la, tm["gen"][opp], 1.0, sf, extra, home)
                    qf = min(1.6, max(0.5, sum(v for k, v in pf.items() if k not in ("app", "cards", "gc")) / full_ret))
                    total_full += sum(pf.values()) + r["bonus90"] * 88 / 90 * qf
                if simulate_gws and ((i < HORIZON and (i == 0 or ep_hint(r))) or (i >= HORIZON and tc_candidate(r))):
                    sim_total += simulate_fixture(rr, lf, la, det["dc_cond"], pts["bonus"], used[i], sf, rng)
                if i == 0 and nxt is None and keep_detail:
                    nxt = dict(det, opp=opp, home=home, drivers=drivers, rot=cong, rot_factor=f_rot, ref=ref, rested=bool(note and note.get("rested")),
                               breakdown={k: round(v, 2) for k, v in pts.items()})
            ep.append(round(total, 2))
            if i < HORIZON:
                epf.append(round(total_full, 2))
            if simulate_gws:
                sims.append(sim_total)
        out.append(dict(p=p, r=nxt_r, ep=ep, av=av, next=nxt, sims=sims, rot_notes=rot_notes, epf=epf, cards=cards, hand=by_hand,
                        comp6={k_: round(v_, 2) for k_, v_ in comp6.items()}))
    return out


def tc_candidate(r):
    """Players worth simulating for Triple Captain planning beyond the six-week window."""
    return r["emins"] >= 60 and r["share_g"] + r["share_a"] >= 0.2


def blended_lambdas(tm, h, a, gw=None):
    """Model expected goals, blended with bookmaker-implied figures where the odds exist."""
    mh, ma = fixture_lambdas(tm, h, a, gw=gw)
    book = tm.get("book", {}).get((h, a))
    if not book:
        return mh, ma
    return BOOK_WEIGHT * book["lh"] + (1 - BOOK_WEIGHT) * mh, BOOK_WEIGHT * book["la"] + (1 - BOOK_WEIGHT) * ma


def ep_hint(r):
    """Only simulate later gameweeks for players who might plausibly matter (keeps runs fast)."""
    return r["emins"] >= 30


# Average bonus points by position, [under 60 minutes, 60+][goals 0, 1, 2+][assists 0, 1+][clean sheet no, yes; goalkeepers
# and defenders only], from both seasons; rare cases lean on a simple rule. It decides which simulated games the bonus goes
# to. A player's average bonus, and so his expected points, stays the same. The old rule (1 + 2 x goals + assists + clean
# sheet) spread it over ordinary games, so the chance of 10+ came out about 40% too low.
BONUS_TABLE = {
    1: [[[[0.04, 0.45], [0.8, 1.15]], [[1.7, 2.05], [2.4, 2.75]], [[3.0, 3.0], [3.0, 3.0]]], [[[0.02, 0.83], [0.72, 1.24]], [[1.7, 2.05], [2.4, 2.75]], [[3.0, 3.0], [3.0, 3.0]]]],
    2: [[[[0.0, 0.45], [0.18, 1.15]], [[0.63, 2.05], [2.4, 2.75]], [[3.0, 3.0], [3.0, 3.0]]], [[[0.01, 0.46], [0.26, 1.73]], [[0.75, 2.32], [1.86, 2.75]], [[2.43, 3.0], [3.0, 3.0]]]],
    3: [[[[0.0, 0.45], [0.09, 1.15]], [[0.58, 2.05], [2.26, 2.75]], [[2.67, 3.0], [3.0, 3.0]]], [[[0.02, 0.45], [0.63, 1.15]], [[1.54, 2.05], [2.36, 2.75]], [[2.9, 3.0], [2.94, 3.0]]]],
    4: [[[[0.0, 0.45], [0.18, 1.15]], [[1.0, 2.05], [2.47, 2.75]], [[2.94, 3.0], [3.0, 3.0]]], [[[0.0, 0.45], [0.18, 1.15]], [[1.54, 2.05], [2.29, 2.75]], [[2.91, 3.0], [3.0, 3.0]]]],
}
# Measured with the table and assist factors from the other season, players projected 2+: [said, now says, happened] and
# the change in log loss with its standard error by gameweek (lower is better).
SIM_TEST = dict(haul=dict(this=[0.033, 0.045, 0.052], last=[0.031, 0.043, 0.052], change=dict(this=[-0.0088, 0.0021], last=[-0.0057, 0.0008])),
                blank=dict(this=[0.572, 0.607, 0.575], last=[0.566, 0.601, 0.592], change=dict(this=[0.0012, 0.0014], last=[-0.0018, 0.0010])))


def simulate_fixture(r, lf, la, dc_cond, bonus_exp, avail, style, rng, n=SIM_N):
    """One fixture played n times: minutes, goals, assists, clean sheet, saves, DEFCON, cards, bonus."""
    pos = r["pos"]
    p60, p1 = r["p60"] * avail, r["p1"] * avail
    u = rng.random(n)
    full, sub = u < p60, (u >= p60) & (u < p60 + p1)
    m_full = r["m60"] if USE_OWN_MINUTES and "m60" in r else 87.0
    m_sub = min(59.0, max(10.0, (r["emins"] - m_full * r["p60"]) / r["p1"])) if r["p1"] > 0.02 else 25.0
    mins = np.where(full, m_full, np.where(sub, m_sub, 0.0))
    pen_team = r.get("pen_rate", 0.0) * min(1.6, lf / 1.35)
    g = rng.poisson(r["share_g"] * max(0.05, lf - pen_team) * style * mins / 90) + rng.poisson(pen_team * pen_weight(r) * mins / 90)
    a = rng.poisson(r["share_a"] * ASSIST_FACTOR[pos] * lf * mins / 90)
    conc = rng.poisson(la, n)
    cs = full & (conc == 0)
    pts = np.where(full, 2, np.where(sub, 1, 0)) + GOAL[pos] * g + ASSIST * a + CLEAN_SHEET[pos] * cs
    if pos <= 2:
        pts = pts - np.where(full, conc // 2, 0)
    if pos == 1:
        pts = pts + np.where(full, rng.poisson(r["save_ratio"] * la, n) // 3, 0)
    if pos in DEFCON_THRESHOLD:
        pts = pts + DEFCON_POINTS * (full & (rng.random(n) < dc_cond))
    pts = pts - (rng.random(n) < r["yc90"] * mins / 90)
    w = np.asarray(BONUS_TABLE[pos])[full.astype(int), np.minimum(g, 2), np.minimum(a, 1), (cs & (pos <= 2)).astype(int)] * (mins > 0)
    k = bonus_exp / w.mean() if w.mean() > 0 else 0.0
    return pts + np.minimum(3, rng.poisson(k * w))


def sim_summary(s):
    if s is None or not len(s):
        return None
    bins = [-99, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 17, 99]   # last bins widen
    hist = np.histogram(s, bins=[b + 0.5 for b in bins])[0] / len(s)
    return dict(mean=round(float(s.mean()), 2), haul=round(float((s >= 10).mean()), 3),
                blank=round(float((s <= 2).mean()), 3), ret=round(float((s >= 4).mean()), 3),
                q=[int(np.percentile(s, 10)), int(np.percentile(s, 50)), int(np.percentile(s, 90))],
                dist=[round(float(x), 3) for x in hist])


# ============================================================ rotation
def rotation_model(ds, gws):
    """Fixture congestion from cup and European games, and how each player's starts react to it."""
    cups = ds.cups
    other = {t: g.sort_values("kickoff") for t, g in cups.groupby("team")} if len(cups) else {}

    def around(team, ko):
        g = other.get(team)
        if g is None or pd.isna(ko):
            return None
        before = g[(g.kickoff < ko) & (g.kickoff >= ko - CONGESTED_BEFORE)]
        after = g[(g.kickoff > ko) & (g.kickoff <= ko + CONGESTED_AFTER)]
        if before.empty and after.empty:
            return None
        pick = before.iloc[-1] if len(before) else after.iloc[0]
        days = (ko - pick.kickoff).total_seconds() / 86400
        return dict(comp=pick.comp, ko=pick.kickoff.isoformat(), days=round(days, 1), before=bool(len(before)))

    fixture = {}
    for r in ds.fixtures[ds.fixtures["event"].isin(gws) & ~ds.fixtures["finished"]].itertuples():
        for team, opp in ((r.team_h, r.team_a), (r.team_a, r.team_h)):
            c = around(team, r.kickoff)
            if c:
                fixture[(team, r.event, opp)] = c

    player = {}
    if len(ds.hist):
        flags = {}
        for r in ds.fixtures[ds.fixtures["finished"]].itertuples():
            for team in (r.team_h, r.team_a):
                flags[(r.id, team)] = around(team, r.kickoff) is not None
        h = ds.hist.assign(cong=[flags.get((f, t), False) for f, t in zip(ds.hist.fixture, ds.hist.team)])
        h["started"] = (h["starts"] > 0) | (h["minutes"] >= 60)
        for pid, g in h.groupby("element"):
            c, n = g[g.cong], g[~g.cong]
            player[pid] = dict(n_c=int(len(c)), s_c=int(c.started.sum()), n_n=int(len(n)), s_n=int(n.started.sum()))
        cm = ds.cup_mins[ds.cup_mins["kickoff"].notna()].sort_values("kickoff")
        for pid, g in cm.groupby("player"):
            last = g.iloc[-1]
            if pid in player:
                player[pid]["cup_by_day"] = {k.date().isoformat(): int(m) for k, m in zip(g.kickoff, g.minutes)}
            if pid in player:
                player[pid].update(last_cup=dict(comp=last.comp, mins=int(last.minutes), ko=last.kickoff.isoformat()),
                                   cup_starts=int((g.minutes >= 60).sum()), cup_games=int((g.minutes > 0).sum()))
    return dict(fixture=fixture, player=player)


RESTED_BOOST = 0.0   # tested on this season: no boost 2.080 MAE, a quarter 2.088, a half 2.099; so rested players just lose the flag


def rotation_factor(ph, cong, r):
    """Scale a player's chance of starting when his team has a cup or European game either side.
    If that game was before the league match and has already been played, what he actually did decides it:
    rested (under 30 minutes) means fresh legs and a likelier start; a full game keeps the usual risk."""
    if not cong or not ph or r["p60"] < 0.3:
        return 1.0, None
    if cong.get("before"):
        ko = pd.Timestamp(cong["ko"])
        if ko < pd.Timestamp.now(tz="UTC") - pd.Timedelta(3, unit="h"):
            mins = (ph.get("cup_by_day") or {}).get(ko.date().isoformat(), 0)
            if mins < 30:
                target = min(0.97, r["p60"] + (1 - r["p60"]) * RESTED_BOOST)
                f = target / max(r["p60"], 0.01)
                return f, dict(cong, rested=True, mins=mins, f=round(f, 2), n_c=ph["n_c"], s_c=ph["s_c"], n_n=ph["n_n"], s_n=ph["s_n"])
    rate_n = ph["s_n"] / ph["n_n"] if ph["n_n"] else None
    if ph["n_c"] >= 2 and rate_n:
        rate_c = ph["s_c"] / ph["n_c"]
        f = min(1.0, max(0.6, rate_c / max(rate_n, 0.1)))
    else:
        f = 0.97
    return f, dict(cong, n_c=ph["n_c"], s_c=ph["s_c"], n_n=ph["n_n"], s_n=ph["s_n"], f=round(f, 2),
                   last_cup=ph.get("last_cup"))


# ========================================================== explanations
def ordinal(n):
    n = int(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def a_an(num):
    """"a 25%", "an 8%", "an 11%", "an 18%", "an 80%"."""
    return f"{'an' if re.match(r'(8|11|18)(?!\d)|8\d(?!\d)', str(num)) else 'a'} {num}"


def blend_words(w):
    """How much the bookmakers count, for "the projection ..."."""
    return "gives each an equal say" if 0.45 <= w <= 0.55 else f"counts the odds for {w:.0%} and the model for {1 - w:.0%}"


def news_words(news):
    """FPL's news as part of a sentence: "Knee injury - 25% chance of playing" -> "knee injury, 25% chance of playing"."""
    s = re.sub(r"\s+", " ", _text(news)).strip().rstrip(".")
    s = s.replace(" - Unknown return date", ", no return date yet").replace(" - Expected back", ", expected back").replace(" - ", ", ")
    return s[0].lower() + s[1:] if len(s) > 1 and s[1].islower() and not s.startswith("Achilles") else s


def news_line(name, status, news, missed, back=False, late=False):
    """The first sentence about a player who isn't fully available. missed: the coming gameweeks a suspension rules him
    out of. back: injured, but due back in time for the coming gameweek; late: that date has come. Returns (sentence, is he out)."""
    w = news_words(news)
    if status == "n":            # at the club but not available: facing his parent club, or away with his country
        return f"{name} isn’t available this week{f' ({w})' if w else ''}.", True
    if status == "u":
        why = w if re.match(r"(has|is|was) ", w) else ""
        return f"{name} {why or 'isn’t in his club’s squad'}, so he can’t be picked.", True
    if status == "s":
        until = re.search(r"until (.+)$", w)
        return f"{name} is suspended{f' until {until.group(1)}' if until else ''} and misses {_list_names([f'GW{g}' for g in missed])}.", True
    if status == "i" and back and not late:
        return f"{name} is injured{f' ({w})' if w else ''} and due back in time for this gameweek. Dates like that often slip, so we count him only in part.", False
    if status == "i" and back:
        return f"{name} has been out{f' ({w})' if w else ''} and was due back by this gameweek, but FPL still lists him as injured. Most players in that position miss out, so we count him only in part.", False
    if status == "i":
        return f"{name} is out{f' ({w})' if w else ''}.", True
    return f"{name} is a doubt{f' ({w})' if w else ''}. This week’s projection allows for that.", False


def starts_line(season, last5, p60):
    """What he has actually started, then a warning (or some hope) where the minutes model sees it differently.
    last5: started or not in his last five league games. p60 None: just the starts (his minutes were checked by hand)."""
    n, k = len(last5), sum(last5)
    games = "league game" if n == 1 else f"{n} league games"
    if season.get("games") and season.get("starts") == season["games"]:
        txt = f"He has started all {season['games']} league games."
    elif n and k == n:
        txt = f"He has started all of the last {games}."
    elif k == 0:
        txt = f"He hasn’t started any of the last {games}"
    else:
        txt = f"He has started {k} of the last {games}"
    if p60 is None:
        return txt.rstrip(".") + "."
    pct = f"{p60:.0%}"
    if k <= 2:
        return txt.rstrip(".") + (f", though we give him {a_an(pct)} chance of 60+ minutes this week." if p60 >= 0.7 else ": his minutes are the big risk.")
    txt = txt.rstrip(".") + "."
    return txt + (f" Even so, we give him only {a_an(pct)} chance of 60+ minutes this week." if p60 < 0.6 else "")


def most_phrase(rank, n=20):
    return "the most in the league" if rank == 1 else f"the {ordinal(rank)}-most" if rank <= n / 2 else \
        ("the fewest in the league" if rank == n else f"the {ordinal(n + 1 - rank)}-fewest")


def explain(item, teams, ttab, prof, pct, tm=None):
    p, r, nx = item["p"], item["r"], item["next"]
    if not nx or r["season"] is None:
        return []
    pid, pos, name = int(p["id"]), r["pos"], _text(p.get("web_name"))
    team, opp = int(p["team"]), nx["opp"]
    T, O = teams[team], teams[opp]
    tt, ot = ttab[team], ttab[opp]
    venue_for = "at home" if nx["home"] else "away"
    ctx = (tm or {}).get("ctx", {}) if tm is not None else {}
    why_opp = lambda side: (" Why: " + ctx[opp][side + "_short"]) if ctx.get(opp, {}).get(side + "_short") else ""
    why_own = lambda side: (" Why: " + ctx[team][side + "_short"]) if ctx.get(team, {}).get(side + "_short") else ""
    s = r["season"]
    pc = pct.get(pid, {})
    why = []

    def add(tone, head, text, stat=None, weight=1.0):
        why.append(dict(t=tone, h=head, s=text, st=stat, w=weight))

    def pstat(key, label):
        q = pc.get(key)
        return dict(p=q["p"], label=label, rank=q["rank"], of=q["of"]) if q and q["ranked"] else None

    attacker = pos >= 3 or r["share_g"] >= 0.08
    if attacker and s["mins"] >= 180:
        q = pc.get("npxg90")
        tone = "up" if q and q["p"] >= 75 else "down" if q and q["p"] <= 30 else "flat"
        rank_txt = f", {ordinal(q['rank'])} of {q['of']} {POS_NAME[pos]}" if q and q["ranked"] else ""
        add(tone, "Shot quality", f"{s['npxg90']:.2f} non-penalty xG per 90{rank_txt}. "
            f"He takes {r['share_g']:.0%} of {T['name']}’s non-penalty expected goals when he’s on the pitch.",
            pstat("npxg90", "npxG per 90"), (3 if pos >= 3 else 1.5) if tone == "up" else 1.2)
        if s["box90"] > 0:
            add("up" if (pc.get("box90") or {}).get("p", 0) >= 80 else "flat", "Box presence",
                f"{s['box90']:.1f} touches in the opposition box per 90 and {s['shots90']:.1f} shots per 90.",
                pstat("box90", "Box touches per 90"), 1.2)
        if s["xa90"] >= 0.12:
            add("up" if (pc.get("xa90") or {}).get("p", 0) >= 75 else "flat", "Creativity",
                f"{s['xa90']:.2f} xA per 90 from {s['chances90']:.1f} chances created per 90.",
                pstat("xa90", "xA per 90"), 1.2)
        if s.get("xgi90_last4") is not None:
            season_xgi = s["xg90"] + s["xa90"]
            if season_xgi > 0.1:
                ch = s["xgi90_last4"] / season_xgi - 1
                if abs(ch) >= 0.2:
                    add("up" if ch > 0 else "down", "Recent form",
                        f"{s['xgi90_last4']:.2f} xG plus xA per 90 over his last four appearances, "
                        f"{'up' if ch > 0 else 'down'} {abs(ch):.0%} on his season rate of {season_xgi:.2f}.",
                        None, 1.4)

    if pos <= 2:
        cs = nx["cs"]
        tone = "up" if cs >= 0.38 else "down" if cs <= 0.22 else "flat"
        add(tone, "Clean sheet chance",
            f"{cs:.0%} chance of a clean sheet. {O['name']} create {ot['xgf']:.2f} xG per match, "
            f"{most_phrase(ot['r_xgf'])}; the model expects {nx['la']:.2f} against {T['short']} {venue_for}." + why_opp("att"),
            None, 2.5)
        if tt.get("xga") is not None:
            add("up" if tt["r_xga"] <= 6 else "down" if tt["r_xga"] >= 15 else "flat", "Team defence",
                f"{T['name']} concede {tt['xga']:.2f} xG per match, {most_phrase(21 - tt['r_xga'])}." + why_own("def"),
                None, 1.2)
    if pos in DEFCON_THRESHOLD and r["dc_games"] >= 2 and (pos != 4):
        gen = O.get("gen", 1.0)
        dc = int(round(nx["breakdown"].get("defcon", 0.0), 2) / DEFCON_POINTS * 100 + 0.5 + 1e-9) / 100     # the chance he earns the points, including whether he plays (dc_p assumes he does); rounded as the app rounds it
        tone = "up" if dc >= 0.45 else "flat"
        busy = ("make opponents defend about as much as the average side" if abs(gen - 1) < 0.005 else
                f"make opponents do {abs(gen - 1):.0%} {'more' if gen >= 1 else 'less'} defending than average")
        add(tone, "DEFCON",
            f"Hit the threshold in {r['dc_hits']} of {r['dc_games']} full matches ({s['dc90']:.1f} per 90). "
            f"{O['name']} {busy}. That makes it {a_an(f'{dc:.0%}')} chance of the {DEFCON_POINTS} points this week, including the chance he plays.",
            pstat("dc90", "DEFCON per 90"), 1.6 if tone == "up" else 0.8)
    if pos == 1:
        add("flat", "Saves", f"{O['name']} take {ot['xgf']:.2f} xG per match; he makes about "
            f"{r['save_ratio']:.1f} saves for every 1 xG faced.", None, 1.0)

    if attacker:
        add("up" if nx["lf"] >= 1.9 else "down" if nx["lf"] <= 1.1 else "flat", "Fixture",
            f"{T['name']} are expected to score {nx['lf']:.2f} {venue_for} against {O['name']}. "
            f"{O['name']} concede {ot['xga']:.2f} xG per match, {most_phrase(21 - ot['r_xga'])}; "
            f"{T['short']} create {tt['xgf']:.2f}, {most_phrase(tt['r_xgf'])}." + why_opp("def"),
            None, 2.2 if nx["lf"] >= 1.9 or nx["lf"] <= 1.1 else 1.0)

    # situational matchup: the strongest positive and negative style links
    od = prof.get(opp, {}).get("def", {})
    if r["profile"] and od and r["np_xg"] >= 0.6:
        picks = nx["drivers"][-1:] + [d for d in nx["drivers"][:1] if d not in nx["drivers"][-1:]]
        for contribution, c in picks:
            info = od[c]
            share = r["profile"][c]
            if contribution > 0.04 and info["idx"] >= 1.15:
                add("up", f"Matchup: {CAT_SHORT[c].lower()}",
                    f"{share:.0%} of his non-penalty xG comes from {CATS[c]}. {O['name']} concede "
                    f"{info['pm']:.2f} xG per match from {CATS[c]}, {info['idx']:.1f}× the league average "
                    f"({most_phrase(info['most'])}).", dict(p=round(100 * (20 - info['most']) / 19),
                                                           label=f"{O['short']} concede from {CAT_SHORT[c].lower()}",
                                                           rank=info["most"], of=20), 2.6)
            elif contribution < -0.04 and info["idx"] <= 0.85:
                add("down", f"Matchup: {CAT_SHORT[c].lower()}",
                    f"{share:.0%} of his non-penalty xG comes from {CATS[c]}, but {O['name']} only concede "
                    f"{info['pm']:.2f} per match there, {info['idx']:.1f}× the league average "
                    f"({most_phrase(info['most'])}).", None, 2.0)
        if abs(nx["style"] - 1) >= 0.02:
            why.append(dict(t="up" if nx["style"] > 1 else "down", h="Style matchup",
                            s=f"Crossing his shot profile with what {O['name']} concede moves his expected goals "
                              f"{abs(nx['style'] - 1):.0%} {'up' if nx['style'] > 1 else 'down'} for this fixture.",
                            st=None, w=0.9))

    for note in item.get("rot_notes", [])[:1]:
        when = pd.Timestamp(note["ko"]).strftime("%a %-d %b")
        side = f"{abs(note['days']):.0f} days {'before' if note['before'] else 'after'}"
        hist_txt = (f" After those games he has started {note['s_c']} of {note['n_c']} league matches, against "
                    f"{note['s_n']} of {note['n_n']} otherwise." if note["n_c"] >= 2 else "")
        last = note.get("last_cup")
        cup_txt = f" He played {last['mins']} minutes in their last {last['comp']} match." if last else ""
        add("down" if note["f"] < 0.9 else "flat", "Rotation risk",
            f"{T['name']} play in the {note['comp']} on {when}, {side} this match.{hist_txt}{cup_txt} " +
            (f"The projection cuts his chance of starting by {1 - note['f']:.0%}." if note["f"] < 0.995
             else "That history says he isn’t rotated, so the projection leaves him alone."),
            None, 2.4 if note["f"] < 0.9 else 1.0)
    if s.get("goals") is not None and s["mins"] >= 450:
        gap = s["goals"] - s.get("xg_total", 0)
        if abs(gap) >= 1.8:
            add("flat", "Finishing", f"{s['goals']} goal{'' if s['goals'] == 1 else 's'} from {s['xg_total']:.1f} xG this season "
                f"({'+' if gap > 0 else '−'}{abs(gap):.1f}). The model works from chances, not goals, so it "
                f"{'expects him to score less often from here' if gap > 0 else 'thinks the goals should come'}.", None, 1.1)

    ref = nx.get("ref")
    if ref and nx.get("pen_extra") and abs(nx["pen_extra"]) >= 0.005:
        hot = ref["pens"] >= 0.28
        add("up" if nx["pen_extra"] > 0 else "down", "Referee",
            f"{ref['name']} gives {ref['pens']:.2f} penalties a game over {ref['n']} matches (league {ref['league']:.2f}). "
            f"{'As first-choice taker' if r.get('taker') else 'With his share of the penalties'} that moves his expected goals {'up' if nx['pen_extra'] > 0 else 'down'} "
            f"{abs(nx['pen_extra']):.2f}.", None, 1.8 if hot else 0.9)
    book = (tm or {}).get("book", {}).get((team, opp) if nx["home"] else (opp, team))
    if book:
        bf, ba = (book["lh"], book["la"]) if nx["home"] else (book["la"], book["lh"])
        mf, ma_ = fixture_lambdas(tm, team, opp) if nx["home"] else fixture_lambdas(tm, opp, team)[::-1]
        win = book["ph"] if nx["home"] else book["pa"]
        add("up" if bf > mf + 0.15 else "down" if bf < mf - 0.15 else "flat", "Bookmakers",
            f"The odds give {T['name']} {a_an(f'{win:.0%}')} chance of winning and {bf:.2f} expected goals "
            f"({ba:.2f} against). The model alone said {mf:.2f}; the projection {blend_words(BOOK_WEIGHT)}.", None, 1.6)

    pen = p.get("penalties_order")
    pw = r.get("pen_w", 0.0) if PEN_PASS_DOWN and not r.get("taker") else 0.0
    if pw >= 0.5:      # the players above him are out or unlikely to be on the pitch this week
        add("up", "Penalties", (f"{ordinal(int(pen))} on FPL’s penalty list" if pen is not None and not pd.isna(pen) else "Not on FPL’s penalty list") +
            f", but the players above him are out or not expected to play much, so he’d take {'' if pw >= 0.97 else f'about {pw:.0%} of '}the penalties while he’s on the pitch.", None, 1.8)
    elif pen is not None and not pd.isna(pen) and int(pen) >= 2 and r.get("pen_xg", 0) >= 0.7:
        add("down", "Penalties", f"He’s scored or taken penalties this season ({r['pen_xg']:.1f} xG from the spot), but FPL now lists him "
            f"as {ordinal(int(pen))} choice, so the projection only gives him penalties when those above him are off the pitch.", None, 2.2)
    if pen is not None and not pd.isna(pen) and int(pen) == 1:
        add("up", "Penalties", "First-choice penalty taker." +
            (f" Penalties have added {r['pen_xg']:.2f} xG this season." if r["pen_xg"] > 0 else ""), None, 1.3)
    corners = p.get("corners_and_indirect_freekicks_order")
    if corners is not None and not pd.isna(corners) and int(corners) == 1:
        add("up", "Set pieces", "On corners and indirect free kicks.", None, 0.8)

    av, by_hand = item["av"][0], item.get("hand")
    if by_hand:
        add("up" if by_hand["a"] == "start" else "down", "Checked by hand", hand_words(by_hand) + (f" FPL’s news: {_text(p.get('news'))}." if _text(p.get("news")) else ""), None, 3)
    elif av < 1:
        add("down", "Availability", f"{_text(p.get('news')) or 'Flagged'}. The projection assumes {a_an(f'{av:.0%}')} chance he plays.",
            None, 3)
    if s["games"] and not by_hand:
        if r["p60"] < 0.7 and av >= 1:
            add("down", "Minutes risk", f"Started {s['starts']} of {s['games']} matches; "
                f"{r['emins']:.0f} expected minutes this week.", None, 2.2)
        elif r["p60"] >= 0.9:
            add("up", "Nailed", f"Started {s['starts']} of {s['games']} matches; {r['emins']:.0f} expected minutes.",
                None, 0.7)

    # home and away form: always part of the reasoning
    tv, ov = tt.get("home" if nx["home"] else "away"), ot.get("away" if nx["home"] else "home")
    if tv and ov and tm is not None:
        here, there = ("at home", "away from home") if nx["home"] else ("away from home", "at home")
        side_t, side_o = ("home", "away") if nx["home"] else ("away", "home")
        adv = (tm["mu_h"] / tm["mu_a"] - 1)
        note = (f" The model counts normal home advantage (home sides create {adv:.0%} more), but not each team’s own "
                f"split: a few games at one venue are mostly noise, and using them made past predictions worse.")
        rec = lambda v: f"{v['w']}W {v['d']}D {v['l']}L"
        lf5 = lambda v: f"last five {v['form']}" if v["n"] >= 5 else f"form {v['form']}"
        lead = (f"{T['name']} {here}: {rec(tv)} from {tv['n']} ({lf5(tv)}), with {tv['xgf']:.2f} xG for and "
                f"{tv['xga']:.2f} against per game. {O['name']} {there}: {rec(ov)} ({lf5(ov)}), ")
        if pos <= 2:
            body = f"creating {ov['xgf']:.2f} xG per game, {most_phrase(ov['r_xgf'])} of any {side_o} side."
            good = tv["r_xga"] <= 6 or ov["r_xgf"] >= 15
            bad = tv["r_xga"] >= 15 or ov["r_xgf"] <= 6
        else:
            body = f"conceding {ov['xga']:.2f} xG per game, {most_phrase(21 - ov['r_xga'])} of any {side_o} side."
            good = tv["r_xgf"] <= 6 or ov["r_xga"] >= 15
            bad = tv["r_xgf"] >= 15 or ov["r_xga"] <= 6
        tone = "up" if good and not bad else "down" if bad and not good else "flat"
        add(tone, "Home and away form", lead + body + note, None, 2.05)

    why.sort(key=lambda x: -x["w"])
    for x in why:
        x.pop("w", None)
    keep = why[:8]
    venue = next((x for x in why if x["h"] == "Home and away form"), None)
    if venue and venue not in keep:
        keep = keep[:7] + [venue]
    return keep


# ============================================================ accuracy
# A team only has 11 x 90 = 990 minutes to share; see cap_team_minutes(). Needed with the old minutes rule, which gave
# every regular starter 90 minutes. Off since v6.48: the minutes model's chances are calibrated, and on top of it the cap
# shaded every forecast down (average bias -0.10 a player) and squeezed bigger squads more than smaller ones.
# Tested both seasons: error per player (RMSE) the same or better without it, bias near zero, top forecasts no longer
# too high (forecasts of 5+: +0.27 and +0.09 against +0.75 and -0.47 with it). Average error (MAE) looks better with
# the cap only because forecasting low suits that measure, so it isn't the deciding test here.
TEAM_MINUTES_CAP = False
TEAM_MINUTES = 990.0


def cap_team_minutes(ds, rates, cap=TEAM_MINUTES):
    """Each player's expected minutes are estimated on their own, so a team's total can come to more than the 990
    minutes that exist (three strikers each expected to play 70 minutes for one place). Where a team's available
    players add up to more than 990, scale their expected minutes, and their chances of playing, down to fit."""
    if not TEAM_MINUTES_CAP:
        return {}
    pl = ds.players
    status = dict(zip(pl["id"].astype(int), pl["status"].fillna("a"))) if "status" in pl else {}
    team = dict(zip(pl["id"].astype(int), pl["team"].astype(int)))
    total = {}
    for pid, r in rates.items():
        if status.get(int(pid), "a") in ("i", "s", "u", "n") or int(pid) not in team:
            continue
        total[team[int(pid)]] = total.get(team[int(pid)], 0.0) + r["emins"]
    scaled = {t: cap / v for t, v in total.items() if v > cap}
    for pid, r in rates.items():
        f = scaled.get(team.get(int(pid)))
        if f:
            r["emins"] *= f
            r["p60"] *= f
            r["p1"] = min(1.0, r["p1"] * f)
    return {int(t): round(f, 3) for t, f in scaled.items()}


def own_changes(ds):
    """{player: ln(ownership now / a week ago)}: from the save before the last deadline in a re-run, from FPL's transfer counts live.
    The two agree closely (correlation 0.94 over three seasons), and with half the week's transfers still to come the live one
    keeps two thirds of what it adds."""
    out, before, n = {}, getattr(ds, "own_before", None), pd.to_numeric(getattr(ds, "managers", None), errors="coerce")
    for p in ds.players.to_dict("records"):
        now = pd.to_numeric(p.get("selected_by_percent"), errors="coerce")
        if before is not None:
            was = before.get(p["id"], now)
        else:
            tin, tout = (pd.to_numeric(p.get(k), errors="coerce") for k in ("transfers_in_event", "transfers_out_event"))
            was = now - 100 * (tin - tout) / n if n and n > 0 and pd.notna(tin) and pd.notna(tout) else now
        out[int(p["id"])] = 0.0 if pd.isna(now) or pd.isna(was) else math.log(max(now, 0.05) / max(was, 0.05))
    return out


def crowd_minutes(ds, rates):
    """Moves each player's chance of 60+ minutes (if available) by how many managers own him and are buying him; the rest of his
    minutes follow. A player who is out is being sold for that, which says nothing about his place when he's back, so only who owns
    him counts. r["crowd"] keeps what changed, for crowd_words."""
    if "selected_by_percent" not in ds.players:
        return
    own = dict(zip(ds.players["id"].astype(int), pd.to_numeric(ds.players["selected_by_percent"], errors="coerce")))
    fit = {int(i) for i, st in zip(ds.players["id"], ds.players["status"].fillna("a") if "status" in ds.players else ["a"] * len(own)) if st in ("a", "d")}
    buying, c = own_changes(ds), CROWD_COEF
    for pid, r in rates.items():
        o = own.get(pid)
        if o is None or pd.isna(o) or r["p60"] <= 0:
            continue
        p, buy = min(0.99, max(0.01, r["p60"])), min(0.7, max(-0.7, buying.get(pid, 0.0))) if pid in fit else 0.0
        z = c["const"] + c["p"] * math.log(p / (1 - p)) + c["buy"] * buy + c["own"] * math.log(max(o, 0.1))
        q = min(0.97, 1 / (1 + math.exp(-z)))
        r["crowd"] = dict(was=r["p60"], now=q, own=float(o), buy=buy)
        r["p1"] = min(1 - q, r["p1"] * min(3.0, (1 - q) / max(1e-6, 1 - r["p60"])))
        r["p60"] = q
        r["emins"] = expected_minutes(r)


def crowd_words(c, p60, least=0.10):
    """The sentence behind a change of `least` or more made by crowd_minutes. Only facts that point the same way are named.
    Nothing if his chance (p60) was changed again afterwards: two figures for one thing would only confuse."""
    if not c or abs(c["now"] - c["was"]) < least or abs(c["now"] - p60) >= 0.005:
        return ""
    up, why = c["now"] > c["was"], []
    if c["buy"] >= 0.1 if up else c["buy"] <= -0.1:
        why.append(f"managers are {'buying' if up else 'selling'} him")
    if c["own"] >= 10 if up else c["own"] < 2:
        why.append(f"{c['own']:.0f}% of managers own him" if up else "few managers own him")
    if not why:
        return ""
    return f"We {'raised' if up else 'lowered'} his chance of playing an hour from {c['was']:.0%} to {c['now']:.0%}, because {' and '.join(why)}."


def fit_and_project(ds, gws, detail=False, simulate=False, book=None, refs=None, hand=None):
    tm = team_model(ds)
    fill_totals(book, tm)
    tm["book"] = book or {}
    tm["refs"] = refs or {}
    prof, league = team_profiles(ds, tm)
    rates = player_model(ds, tm)
    if USE_CROWD_MINUTES:
        crowd_minutes(ds, rates)
    tm["minutes_capped"] = cap_team_minutes(ds, rates)
    try:
        tm["mrisk"] = returning_rivals(ds, rates, tm["last_gw"])
    except Exception as e:      # a warning must never stop a run
        print("Returning players check failed:", e)
        tm["mrisk"] = {}
    if RETURN_P60_MULT < 1:
        for q in tm["mrisk"]:
            r = rates.get(q)
            if r:
                lost = r["p60"] * (1 - RETURN_P60_MULT)
                r["p60"] -= lost
                r["p1"] = min(1.0 - r["p60"], r["p1"] + 0.5 * lost)
                r["emins"] = expected_minutes(r)
    if tm.get("kp"):
        kgws = list(range(min(gws), 39))
        tm["kp_q"] = key_player_q(ds, rates, kgws, upcoming_dates(ds, kgws), tm["kp"])
    rot = rotation_model(ds, gws)
    return tm, prof, league, rates, rot, project(ds, tm, rates, prof, gws, keep_detail=detail, rot=rot,
                                                 simulate_gws=simulate, hand=hand)


def actual_points(ds, k):
    actual = ds.hist[ds.hist["event"] == k].groupby("element").agg(pts=("event_points", "sum"), mins=("minutes", "sum"))
    done = ds.fixtures[ds.fixtures["finished"] & (ds.fixtures["event"] == k)]
    return actual, set(done["team_h"]) | set(done["team_a"])


AVG_PULL = 3     # games' worth of one point each in the simple average


def simple_average(ds):
    """The yardstick anyone could work out: a player's points per club game this season, pulled towards 1 point (as if
    he'd had AVG_PULL more games of 1), times his chance of being fit. ds: the data before the deadline (at_cutoff).
    {player: points}"""
    done = ds.fixtures[ds.fixtures["finished"]]
    games = pd.concat([done["team_h"], done["team_a"]]).value_counts().to_dict()
    pts = ds.hist.groupby("element")["event_points"].sum().to_dict() if len(ds.hist) else {}
    return {int(p["id"]): (pts.get(int(p["id"]), 0) + AVG_PULL) / (games.get(int(p["team"]), 0) + AVG_PULL) * availability(p, {}, [0])[0]
            for p in ds.players.to_dict("records")}


def top_pick(df, col):
    """Points from picking the player with the highest `col` as captain; players tied at the top share the pick."""
    d = df[df[col].notna()]
    if d.empty:
        return None, 0
    top = d[d[col] >= d[col].max() - 1e-9]
    v = round(float(top.pts.mean()), 1)
    return (int(v) if v == int(v) else v), len(top)


def extra_scores(df):
    """One gameweek's other measures, for us, FPL and the simple average, on the same players as the average error.
    rmse: typical miss with big misses counted more. rank: how well the order of players matched the order of their
    points (0 none, 1 perfect). df: ours, fpl, avg, pts."""
    both = df[((df.ours >= 1) | (df.fpl.fillna(0) >= 1)) & df.fpl.notna()]
    if not len(both):
        return {}
    out = dict(mae_avg=round(float((both.avg - both.pts).abs().mean()), 3))
    for col, tail in (("ours", ""), ("fpl", "_fpl"), ("avg", "_avg")):
        out["rmse" + tail] = round(float(((both[col] - both.pts) ** 2).mean()) ** 0.5, 3)
        c = both[col].corr(both.pts, method="spearman") if len(both) >= 5 else np.nan
        out["rank" + tail] = round(float(c), 3) if pd.notna(c) else None
        out[f"cap{tail}_pts"] = top_pick(df, col)[0]
    return out


def extra_summary(weeks):
    """Season totals of extra_scores: every gameweek counts once; rmse is pooled over them."""
    out = {}
    for tail in ("", "_fpl", "_avg"):
        for key, name in (("mae", "mae"), ("rmse", "rmse"), ("rank", "rank"), ("cap", "cap")):
            v = [w.get(f"cap{tail}_pts" if key == "cap" else key + tail) for w in weeks]
            v = np.array([x for x in v if x is not None], dtype=float)
            if len(v):
                out[name + tail] = round(float(np.sqrt((v ** 2).mean()) if key == "rmse" else v.mean()), 2 if key == "cap" else 3)
    return out


def last_season_scores(prev, acc):
    """extra_scores for last season from the saved backtest: its projections, FPL's and the points are in stack_rows, so
    nothing is projected again. {gameweek: scores}"""
    out = {}
    d = pd.DataFrame([r[:7] for r in acc.get("stack_rows") or []], columns=["gw", "ours", "fpl", "pts", "xgi", "pos", "id"])
    d["fpl"] = pd.to_numeric(d["fpl"], errors="coerce")
    for k, g in d.groupby("gw"):
        avg = simple_average(at_cutoff(prev, int(k) - 1))
        out[int(k)] = extra_scores(g.assign(avg=[avg.get(int(i), 0.0) for i in g["id"]]))
    return out


def score_week(df, k):
    """Compare one gameweek's projections with what happened. df: id, n, pos, ours, fpl, avg, pts, mins."""
    pool = df[(df.ours >= 1) | (df.fpl.fillna(0) >= 1)]
    both = pool.dropna(subset=["fpl"])
    played = both[both.mins > 0]
    best = df.sort_values("pts", ascending=False).iloc[0]
    cap = df.sort_values("ours", ascending=False).iloc[0]
    fcap = both.sort_values("fpl", ascending=False).iloc[0] if len(both) else None
    (cap_pts, cap_n), (fcap_pts, fcap_n) = top_pick(df, "ours"), top_pick(both, "fpl")
    by_pos = {}
    for pos in (1, 2, 3, 4):
        b = both[both.pos == pos]
        if len(b) >= 5:
            by_pos[pos] = [round(float((b.ours - b.pts).abs().mean()), 2), round(float((b.fpl - b.pts).abs().mean()), 2)]
    return dict(
        gw=k, n=len(both),
        mae=round(float((both.ours - both.pts).abs().mean()), 3),
        mae_fpl=round(float((both.fpl - both.pts).abs().mean()), 3) if len(both) else None,
        corr=round(float(played.ours.corr(played.pts, method="spearman")), 3) if len(played) > 5 else None,
        corr_fpl=round(float(played.fpl.corr(played.pts, method="spearman")), 3) if len(played) > 5 else None,
        top10=round(float(df.nlargest(10, "ours").pts.mean()), 2),
        top10_fpl=round(float(both.nlargest(10, "fpl").pts.mean()), 2) if len(both) else None,
        cap=dict(n=cap.n, proj=round(cap.ours, 1), pts=cap_pts, tied=cap_n),       # tied: players level at the top; pts is their average
        cap_fpl=dict(n=fcap.n, proj=round(fcap.fpl, 1), pts=fcap_pts, tied=fcap_n) if fcap is not None else None,
        **(extra_scores(df) if "avg" in df else {}),
        best=dict(n=best.n, pts=int(best.pts)), by_pos=by_pos,
        over=[dict(n=r.n, proj=round(r.ours, 1), pts=int(r.pts)) for r in pool.assign(d=pool.ours - pool.pts).nlargest(3, "d").itertuples()],
        under=[dict(n=r.n, proj=round(r.ours, 1), pts=int(r.pts)) for r in pool.assign(d=pool.pts - pool.ours).nlargest(3, "d").itertuples()],
    ), pool


def summarise(weeks):
    if not weeks:
        return {}
    W = pd.DataFrame(weeks)
    return dict(
        gws=[int(W.gw.min()), int(W.gw.max())], n=len(W),
        mae=round(float(W.mae.mean()), 3), mae_fpl=round(float(W.mae_fpl.mean()), 3),
        corr=round(float(W["corr"].mean()), 3), corr_fpl=round(float(W["corr_fpl"].mean()), 3),
        top10=round(float(W.top10.mean()), 2), top10_fpl=round(float(W.top10_fpl.mean()), 2),
        cap=round(float(np.mean([w["cap"]["pts"] for w in weeks])), 2),
        cap_fpl=round(float(np.mean([w["cap_fpl"]["pts"] for w in weeks if w["cap_fpl"]])), 2),
        best=round(float(np.mean([w["best"]["pts"] for w in weeks])), 2),
        wins=int(sum(1 for w in weeks if w["mae_fpl"] is not None and w["mae"] < w["mae_fpl"])),
        **{k: v for k, v in extra_summary(weeks).items() if k not in ("mae", "mae_fpl", "cap", "cap_fpl")},
    )


def backtest(ds, first=4):
    last = int(ds.fixtures.loc[ds.fixtures["finished"], "event"].max())
    weeks, calib, calib_odds, stack = [], [], [], []
    for k in range(first, last + 1):
        cut = at_cutoff(ds, k - 1)
        if cut.players.empty:
            continue
        tm_k, *_, proj = fit_and_project(cut, [k], detail=True)
        calib_odds += odds_rows_for(ds, tm_k, k)
        actual, played_teams = actual_points(ds, k)
        avg = simple_average(cut)
        rows = []
        for it in proj:
            pid = int(it["p"]["id"])
            if int(it["p"]["team"]) not in played_teams:
                continue
            a = actual.loc[pid] if pid in actual.index else None
            fpl = it["p"].get("ep_next")
            rows.append(dict(id=pid, n=_text(it["p"].get("web_name")), pos=it["r"]["pos"], ours=it["ep"][0],
                             fpl=float(fpl) if fpl is not None and not pd.isna(fpl) else None, avg=avg.get(pid, 0.0),
                             pts=float(a["pts"]) if a is not None else 0.0, mins=float(a["mins"]) if a is not None else 0.0))
            nx = it.get("next") or {}
            if it["ep"][0] >= 0.5 or (rows[-1]["fpl"] or 0) >= 0.5:
                stack.append([k, round(it["ep"][0], 2), rows[-1]["fpl"], rows[-1]["pts"],
                              round(nx.get("xg", 0) + nx.get("xa", 0), 3), it["r"]["pos"], pid])
        df = pd.DataFrame(rows)
        if df.empty:
            continue
        week, _ = score_week(df, k)
        weeks.append(week)
        calib.append(df[["ours", "pts", "fpl"]])
    cal = []
    if calib:
        c = pd.concat(calib)
        for lo, hi in [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 99)]:
            b = c[(c.ours >= lo) & (c.ours < hi)]
            if len(b) >= 5:
                cal.append(dict(lo=lo, hi=hi if hi < 99 else None, n=len(b), proj=round(float(b.ours.mean()), 2),
                                actual=round(float(b.pts.mean()), 2)))
    return dict(summary=summarise(weeks), weeks=weeks, calibration=cal, odds_rows=calib_odds, stack_rows=stack)


# Settings fitted on past matches, each with a twin fitted without last season (NAME_NOT_LAST) for its own backtest.
SETTINGS_NOT_LAST = ("MINUTES_COEF", "OWN_MINUTES", "FLAG_CHANCE", "RETURN_SHARE", "CROWD_COEF", "DEFCON_FIT", "XG_PER", "BONUS_FROM_SHARES")


def backtest_last_season(prev, cache=None):
    """Last season's backtest with settings that never saw it (SETTINGS_NOT_LAST), so it stays a test on unseen games.
    Ordinary runs don't load last season's cup matches (midweek rotation needs them), so they're fetched here."""
    if prev.cups.empty:
        try:
            cups, cup_mins = load_cups(CORE.format(season=PREV_SEASON), cache, prev.code2id)
            prev = SimpleNamespace(**{**vars(prev), "cups": cups, "cup_mins": cup_mins})
        except Exception as e:      # extra detail only: the backtest still runs without it
            print("Last season's cup matches not loaded:", e)
    g = globals()
    shipped = {n: g[n] for n in SETTINGS_NOT_LAST}
    g.update({n: g[n + "_NOT_LAST"] for n in SETTINGS_NOT_LAST})
    try:
        return backtest(prev)
    finally:
        g.update(shipped)


# ============================================================ FPL Lab score
KAPPAS = [0, 0.5, 1, 1.5, 2, 3, 4]


def disagreement_record(rows, gap=1.5):
    """When our projection and FPL's differ by `gap` or more, who was closer to what the player actually scored?
    Split by whether we were above or below FPL. rows: backtest stack rows [gw, ours, fpl, pts, xgi, pos, id]."""
    rs = [r for r in rows if r[2] is not None and abs(r[1] - r[2]) >= gap]
    def part(sel):
        sel = [r for r in sel if abs(r[3] - r[1]) != abs(r[3] - r[2])]
        if not sel:
            return None
        closer = sum(abs(r[3] - r[1]) < abs(r[3] - r[2]) for r in sel) / len(sel)
        mean = lambda k: round(sum(r[k] for r in sel) / len(sel), 2)
        return dict(n=len(sel), closer=round(closer, 3), actual=mean(3), ours=mean(1), fpl=mean(2))
    return dict(gap=gap, all=part(rs), higher=part([r for r in rs if r[1] > r[2]]), lower=part([r for r in rs if r[1] < r[2]]))


def lab_tuning(rows):
    """Our own points system, learned from the backtests. rows: (season, *stack row).
    1. Lab points: a blend of the structural model and FPL's own expected points, with the weight
       that best predicted actual points.
    2. Lab captain score: Lab points plus kappa x expected goal involvements. Goals and assists are
       where hauls come from, so this rewards upside. Kappa is the value whose top pick each
       gameweek scored the most actual points."""
    df = pd.DataFrame(rows, columns=["season", "gw", "ours", "fpl", "pts", "xgi", "pos", "id"])
    df = df[df.fpl.notna()]
    week = ["season", "gw"]           # GW10 of last season and GW10 of this one are two different weeks
    n_weeks = df.groupby(week).ngroups
    if n_weeks < 5:
        return None
    best_w, best_err, errs = 0.0, None, {}
    for w in [x / 20 for x in range(0, 11)]:
        pred = (1 - w) * df.ours + w * df.fpl
        e = float((pred - df.pts).abs().mean())      # average error, the measure the app reports
        errs[w] = e
        if best_err is None or e < best_err - 1e-9:
            best_w, best_err = w, e
    # FPL's figure is only mixed in for a real improvement: 0.01 points or more on average, and at least two standard
    # errors over the gameweeks. A tie at the third decimal isn't a reason to use it.
    tested = best_w
    if best_w:
        saved = ((df.ours - df.pts).abs() - ((1 - best_w) * df.ours + best_w * df.fpl - df.pts).abs()).groupby([df.season, df.gw]).mean()
        if errs[0.0] - errs[best_w] < 0.01 or saved.mean() < 2 * saved.std() / math.sqrt(len(saved)):
            best_w = 0.0
    df["lab"] = (1 - best_w) * df.ours + best_w * df.fpl
    caps = {}
    for kappa in KAPPAS:
        picks = df.assign(score=df.lab + kappa * df.xgi).sort_values("score", ascending=False).groupby(week).head(1)
        caps[kappa] = round(float(picks.pts.mean()), 3)
    # with ~35 captain picks, a gap of under half a point a week is one lucky pick, so keep the simplest setting
    # (no bonus) unless a bonus is clearly better
    top = max(caps.values())
    best_k = min(k for k in caps if caps[k] >= top - 0.5)
    fpl_picks = [top_pick(g, "fpl")[0] for _, g in df.groupby(week)]
    best_pick = df.sort_values("pts", ascending=False).groupby(week).head(1)
    return dict(w_fpl=best_w, w_tested=tested, kappa=best_k, n=len(df), gws=n_weeks,
                mae_model=round(float((df.ours - df.pts).abs().mean()), 3),
                mae_lab=round(float((df.lab - df.pts).abs().mean()), 3),
                mae_fpl=round(float((df.fpl - df.pts).abs().mean()), 3),
                cap=caps, cap_fpl=round(float(np.mean(fpl_picks)), 3), cap_best=round(float(best_pick.pts.mean()), 3))



# ======================================================== narratives
def _list_names(items):
    items = [x for x in items if x]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def absence_line(pid, name, side, a_with, a_wo, n_with, n_wo, p, r, eff, team="They"):
    """The "missing player" sentence, written for whether he's out, a doubt or fit (v6.61; it used to say
    "Losing X has hurt" even when X was fit and playing). Returns (text, importance score)."""
    verb = "concede" if side == "def" else "create"
    status = str(p.get("status", "a") or "a")
    chance = p.get("chance_of_playing_next_round")
    chance = None if chance is None or pd.isna(chance) else int(float(chance))
    news = _text(p.get("news")).strip().rstrip(".")
    nums_wo = f"{team} {verb} {a_wo:.2f} xG a game in the {n_wo} without him, {a_with:.2f} in the {n_with} with him"
    nums_with = f"{team} {verb} {a_with:.2f} xG a game with him ({n_with} games), {a_wo:.2f} without him ({n_wo})"
    note = ""
    if eff and eff.get("pid") == pid:
        pct = round(100 * abs(eff["e_wo"] / eff["e_with"] - 1))
        small = n_with < 8 or n_wo < 8
        if pct >= 1:
            note = (f" The projections count this at about {pct}%" + (f", less than the raw gap because {min(n_with, n_wo)} games is a small sample" if small else "")
                    + ", weighted by his chance of playing.")
        else:
            note = " Over so few games that’s mostly noise, so the projections barely move."
    if status in ("i", "u", "n", "s") or chance == 0:
        why = f" ({news})" if news else ""
        return f"{name} is out{why}, and it shows: {nums_wo}." + note, 2.6
    if status == "d" or (chance is not None and chance < 100):
        c = f" ({chance}% chance of playing)" if chance is not None else ""
        return f"{name} is a doubt{c}: {nums_with}." + note, 2.3
    if (r.get("p60") or 0) >= 0.5:
        return f"{name} is fit: {nums_with}." + note, 1.2
    return (f"{name} is fit but doesn’t always start (about {round(100 * (r.get('p60') or 0))}% chance of 60+ minutes): "
            f"{nums_with}." + note), 1.5


def narratives(ds, tm, ttab, rates):
    """Plain-English reasons behind the numbers: who a team has played, which games skew the averages,
    where the chances come from, red cards, missing players and recent trends. Same for players."""
    m = tm["m"]
    if m.empty:
        return {}, {}
    names = dict(zip(ds.teams["id"], ds.teams["name"]))
    short = dict(zip(ds.teams["id"], ds.teams["short_name"]))
    att, dfn, ids = tm["att"], tm["dfn"], tm["ids"]
    h = ds.hist.copy()
    h["red_cards"] = pd.to_numeric(h.get("red_cards", 0), errors="coerce").fillna(0)
    reds = h.groupby(["fixture", "team"])["red_cards"].sum().to_dict()
    pos_of = dict(zip(ds.players["id"], ds.players["element_type"]))
    pname = dict(zip(ds.players["id"], ds.players["web_name"]))
    pl_now = {int(p["id"]): p for p in ds.players[["id", "status", "chance_of_playing_next_round", "news"]].to_dict("records")} \
        if {"status", "chance_of_playing_next_round", "news"} <= set(ds.players.columns) else {}
    shots = ds.shots
    pens_conceded = shots[shots["pen"]].groupby("opp").size().to_dict() if len(shots) else {}
    pens_won = shots[shots["pen"]].groupby("team").size().to_dict() if len(shots) else {}
    league_pens = np.mean([pens_conceded.get(t, 0) for t in ids]) if ids else 0

    # each team's games, from its own side
    games = {}
    for r in m.itertuples():
        games.setdefault(r.h, []).append(dict(fx=r.id, ev=r.ev, opp=r.a, home=True, xf=r.xh, xa=r.xa, gf=r.gh, ga=r.ga))
        games.setdefault(r.a, []).append(dict(fx=r.id, ev=r.ev, opp=r.h, home=False, xf=r.xa, xa=r.xh, gf=r.ga, ga=r.gh))
    tough_def = {t: np.mean([att[g["opp"]] for g in games.get(t, [])]) for t in ids if games.get(t)}   # attacks faced
    tough_att = {t: np.mean([dfn[g["opp"]] for g in games.get(t, [])]) for t in ids if games.get(t)}   # defences faced
    rank = lambda d, t, rev: 1 + sorted(d, key=lambda k: -d[k] if rev else d[k]).index(t)
    adj_def_rank = {t: 1 + sorted(ids, key=lambda k: dfn[k]).index(t) for t in ids}     # 1 = best defence
    adj_att_rank = {t: 1 + sorted(ids, key=lambda k: -att[k]).index(t) for t in ids}     # 1 = best attack

    team_ctx = {}
    for t in ids:
        g = sorted(games.get(t, []), key=lambda x: x["ev"])
        if len(g) < 3:
            continue
        tt = ttab[t]
        out = {"def": [], "att": [], "def_short": None, "att_short": None}
        for side in ("def", "att"):
            key, avg = ("xa", tt["xga"]) if side == "def" else ("xf", tt["xgf"])
            lines, scores = [], []
            # schedule
            if side == "def":
                faced, frank = tough_def[t], rank(tough_def, t, True)
                top = sorted(g, key=lambda x: -att[x["opp"]])[:3]
                raw_rank, adj = tt["r_xga"], adj_def_rank[t]
                kind = "attacks"
            else:
                faced, frank = tough_att[t], 21 - rank(tough_att, t, False)   # 1 = toughest defences faced
                top = sorted(g, key=lambda x: dfn[x["opp"]])[:3]
                raw_rank, adj = tt["r_xgf"], adj_att_rank[t]
                kind = "defences"
            who = _list_names([names[x["opp"]] for x in top])
            if frank <= 5:
                txt = (f"They’ve faced the {ordinal(frank) + '-' if frank > 1 else ''}toughest set of {kind} in the league so far, "
                       f"including {who}. ")
                txt += (f"Allowing for that, the model rates them {ordinal(adj)}, better than their raw "
                        f"{ordinal(raw_rank)} suggests." if adj < raw_rank - 1 else
                        f"Even allowing for that, the model still rates them {ordinal(adj)}.")
                lines.append(("schedule", txt)); scores.append(3 if abs(adj - raw_rank) >= 3 else 2)
            elif frank >= 16:
                easy = _list_names([names[x["opp"]] for x in sorted(g, key=lambda x: att[x["opp"]] if side == "def" else -dfn[x["opp"]])[:3]])
                txt = (f"Their fixtures have been kind: the {ordinal(21 - frank) + '-' if frank < 20 else ''}easiest set of {kind} "
                       f"faced, including {easy}. ")
                txt += (f"Allowing for that, the model rates them {ordinal(adj)}, not the {ordinal(raw_rank)} the raw numbers suggest."
                        if adj > raw_rank + 1 else f"Even so, the model still rates them {ordinal(adj)}.")
                lines.append(("schedule", txt)); scores.append(3 if abs(adj - raw_rank) >= 3 else 2)
            else:
                lines.append(("schedule", f"Their opponents so far have been about average in {kind[:-1] if kind == 'attacks' else 'defence'}, so the raw numbers are a fair guide: "
                                          f"the model rates them {ordinal(adj)}."))
                scores.append(0.5)
            # one game skewing the average
            big = max(g, key=lambda x: x[key])
            rest = [x[key] for x in g if x is not big]
            if big[key] >= 2.2 and big[key] / max(1e-6, sum(x[key] for x in g)) >= 0.22 and rest:
                lines.append(("skew", f"One game does a lot of the work: {big[key]:.1f} xG "
                                      f"{'against' if side == 'def' else 'for'} them "
                                      f"{'at home to' if big['home'] else 'away at'} {names[big['opp']]} in GW{big['ev']}. "
                                      f"Without it they average {np.mean(rest):.2f} a game rather than {avg:.2f}."))
                scores.append(2.5)
            # red cards
            own_reds = [x for x in g if reds.get((x["fx"], t), 0) > 0]
            opp_reds = [x for x in g if reds.get((x["fx"], x["opp"]), 0) > 0]
            # v6.61: only when the red-card games really were worse (or better) than the rest, as the sentence says
            xa_red = np.mean([x["xa"] for x in own_reds]) if own_reds else 0.0
            xa_rest = np.mean([x["xa"] for x in g if x not in own_reds] or [0])
            if side == "def" and own_reds and xa_red - xa_rest >= 0.3:
                lines.append(("reds", f"They’ve had a player sent off in {len(own_reds)} game{'s' if len(own_reds) > 1 else ''} "
                                      f"({_list_names([names[x['opp']] + ' GW' + str(x['ev']) for x in own_reds])}), and "
                                      f"playing with ten men pushes the xG against up: {np.mean([x['xa'] for x in own_reds]):.2f} a game in those, "
                                      f"{np.mean([x['xa'] for x in g if x not in own_reds] or [0]):.2f} otherwise."))
                scores.append(2)
            xf_red = np.mean([x["xf"] for x in opp_reds]) if opp_reds else 0.0
            xf_rest = np.mean([x["xf"] for x in g if x not in opp_reds] or [0])
            if side == "att" and opp_reds and xf_red - xf_rest >= 0.3:
                lines.append(("reds", f"Opponents have been down to ten men in {len(opp_reds)} of their games "
                                      f"({_list_names([names[x['opp']] + ' GW' + str(x['ev']) for x in opp_reds])}), which flatters the attacking "
                                      f"numbers a little: {xf_red:.2f} xG a game in those, {xf_rest:.2f} otherwise."))
                scores.append(1.5)
            # where the chances come from
            prof = tm.get("prof", {}).get(t, {}).get(side, {})
            if prof:
                best = max(("setpiece", "fast", "head"), key=lambda c: prof[c]["idx"])
                worst = min(("setpiece", "fast", "head"), key=lambda c: prof[c]["idx"])
                if prof[best]["idx"] >= 1.3:
                    lines.append(("source", f"A lot of it comes from {CATS[best]}: {prof[best]['pm']:.2f} xG a game, "
                                            f"{prof[best]['idx']:.1f}× the league average. "
                                            + ({"setpiece": "Set-piece weakness usually comes from height or marking set-ups, so it tends to persist.",
                                                "head": "Losing aerial duels in the box is usually about personnel and height, so it tends to persist.",
                                                "fast": "That points to a team caught upfield when they lose the ball, which tends to persist unless the shape changes."}[best]
                                               if side == "def" else "That’s a repeatable strength, so expect it to continue.")))
                    scores.append(2.2)
                elif prof[worst]["idx"] <= 0.7:
                    lines.append(("source", f"They give little away from {CATS[worst]} ({prof[worst]['idx']:.1f}× the league average)."
                                  if side == "def" else f"They rarely threaten from {CATS[worst]} ({prof[worst]['idx']:.1f}× the league average)."))
                    scores.append(1)
            if side == "def" and pens_conceded.get(t, 0) >= max(3, league_pens * 2):
                lines.append(("pens", f"They’ve given away {pens_conceded[t]} penalties, worth about {0.76 * pens_conceded[t]:.1f} xG on their own."))
                scores.append(2)
            if side == "att" and pens_won.get(t, 0) >= 3:
                lines.append(("pens", f"They’ve won {pens_won[t]} penalties, about {0.76 * pens_won[t]:.1f} of their xG."))
                scores.append(1.5)
            # missing players
            team_h = h[h["team"] == t]
            fx_ids = [x["fx"] for x in g]
            if side == "def":
                cands = team_h[team_h["element"].map(pos_of).isin([1, 2])].groupby("element")["minutes"].sum().nlargest(3).index
            else:
                cands = team_h[team_h["element"].map(pos_of).isin([3, 4])].groupby("element")["xg"].sum().nlargest(2).index
            for pid in cands:
                ph = team_h[team_h["element"] == pid].set_index("fixture")["minutes"]
                played = [x for x in g if ph.get(x["fx"], 0) >= 60]
                missed = [x for x in g if ph.get(x["fx"], 0) < 30]
                if len(played) >= 2 and len(missed) >= 2:
                    a1, a2 = np.mean([x[key] for x in played]), np.mean([x[key] for x in missed])
                    if (side == "def" and a2 - a1 >= 0.4) or (side == "att" and a1 - a2 >= 0.4):
                        txt, sc = absence_line(pid, pname.get(pid, "a key player"), side, a1, a2, len(played), len(missed),
                                               pl_now.get(pid, {}), rates.get(pid) or {}, (tm.get("kp") or {}).get((t, "dfn" if side == "def" else "att")),
                                               names.get(t, "They"))
                        lines.append(("absence", txt))
                        scores.append(sc)
                        break
            # trend
            if len(g) >= 7:
                last, before = np.mean([x[key] for x in g[-4:]]), np.mean([x[key] for x in g[:-4]])
                ch = last / max(1e-6, before) - 1
                if abs(ch) >= 0.25:
                    better = (ch < 0) if side == "def" else (ch > 0)
                    lines.append(("trend", f"The trend is {'improving' if better else 'getting worse'}: {last:.2f} xG "
                                           f"{'against' if side == 'def' else 'for'} a game over the last four, "
                                           f"against {before:.2f} before that."))
                    scores.append(1.8)
            # finishing and goalkeeping
            gsum, xsum = int(sum(x["ga" if side == "def" else "gf"] for x in g)), sum(x[key] for x in g)
            if abs(gsum - xsum) >= 3:
                if side == "def":
                    lines.append(("luck", f"They’ve conceded {gsum} from {xsum:.1f} xG. " + (
                        "Good goalkeeping or luck is keeping the score down, and that rarely lasts." if gsum < xsum
                        else "Bad luck or poor goalkeeping has cost them, so results should improve if the chances stay the same.")))
                else:
                    lines.append(("luck", f"They’ve scored {gsum} from {xsum:.1f} xG. " + (
                        "Finishing above the chances usually cools off." if gsum > xsum
                        else "The goals should come if they keep making these chances.")))
                scores.append(1.6)
            order = sorted(range(len(lines)), key=lambda i: -scores[i])
            out[side] = [lines[i][1] for i in order]
            notable = [i for i in order if scores[i] >= 2]
            out[side + "_short"] = lines[notable[0]][1] if notable else None
        team_ctx[t] = out

    # players
    sh = shots
    pos_xg_per_shot = {}
    if len(sh):
        tmp = sh[~sh["pen"]].assign(pos=sh["player"].map(pos_of))
        per = tmp.groupby("player")["xg"].agg(["sum", "count"])
        per = per[per["count"] >= 8].join(tmp.groupby("player")["pos"].first())
        pos_xg_per_shot = (per["sum"] / per["count"]).groupby(per["pos"]).median().to_dict()
    player_ctx = {}
    for pid, r in rates.items():
        s_ = r.get("season") or {}
        if s_.get("mins", 0) < 270:
            continue
        lines = []
        g = h[(h["element"] == pid) & (h["minutes"] > 0)]
        tot_xg = float(g["xg"].sum())
        nm = pname.get(pid, "He")
        if tot_xg >= 0.5 and len(sh):
            ps0 = sh[sh["player"] == pid]
            if len(ps0):
                inbox = ps0[ps0["zone"].isin(["six", "central", "wide"]) & ~ps0["pen"]]
                lines.append(f"Where it comes from: {len(ps0)} shots worth {ps0['xg'].sum():.1f} xG "
                             f"({len(ps0) / max(1, s_["mins"]) * 90:.1f} per 90), with {len(inbox) / max(1, len(ps0)):.0%} taken inside the box"
                             + (f" and {int(ps0['pen'].sum())} penalt{'y' if int(ps0['pen'].sum()) == 1 else 'ies'}" if ps0["pen"].any() else "") + ".")
        if tot_xg >= 0.8:
            ps = sh[sh["player"] == pid] if len(sh) else sh
            pen = float(ps[ps["pen"]]["xg"].sum()) if len(ps) else 0
            if pen / tot_xg >= 0.3:
                lines.append(f"{pen / tot_xg:.0%} of his {tot_xg:.1f} xG has come from penalties, so his open-play threat is lower than the headline number.")
            npx = ps[~ps["pen"]] if len(ps) else ps
            if len(npx) >= 8 and pos_xg_per_shot.get(r["pos"]):
                q, base = float(npx["xg"].mean()), pos_xg_per_shot[r["pos"]]
                if q >= base * 1.35:
                    lines.append(f"He gets into good positions: {q:.2f} xG per shot, against {base:.2f} for a typical {POS_NAME[r['pos']][:-1]}. "
                                 f"That points to movement in the box, which is the most reliable kind of threat.")
                elif q <= base * 0.7:
                    lines.append(f"Lots of his shots are speculative: {q:.2f} xG per shot, against {base:.2f} for a typical {POS_NAME[r['pos']][:-1]}, "
                                 f"so the volume flatters him.")
            prof = r.get("profile") or {}
            if prof.get("setpiece", 0) >= 0.45 and r["pos"] <= 2:
                lines.append(f"Most of his threat ({prof['setpiece']:.0%}) comes from set pieces, so it depends on his team winning corners and free kicks.")
            elif prof.get("head", 0) >= 0.45:
                lines.append(f"{prof['head']:.0%} of his chances are headers, so he relies on crosses and set pieces reaching him.")
            if len(g) >= 4:
                best = g.loc[g["xg"].idxmax()]
                if best["xg"] >= 1.0 and best["xg"] / tot_xg >= 0.3:
                    lines.append(f"One game inflates it: {best['xg']:.1f} xG {'at home to' if best['was_home'] else 'away at'} "
                                 f"{names.get(best['opp'], 'one opponent')} in GW{int(best['event'])}, "
                                 f"{best['xg'] / tot_xg:.0%} of his season. Take that out and he averages "
                                 f"{(tot_xg - best['xg']) / max(1, g['minutes'].sum() - best['minutes']) * 90:.2f} xG per 90.")
        if len(g) >= 3:
            w_ = g["minutes"].to_numpy()
            faced = float(np.average([dfn[o] for o in g["opp"]], weights=w_))
            if faced >= 1.12 and r["pos"] >= 3:
                lines.append(f"He’s played against weaker defences than average so far (they’ve conceded {faced - 1:.0%} more than a typical side), "
                             f"so his rates may dip as the fixtures get harder.")
            elif faced <= 0.88 and r["pos"] >= 3:
                lines.append(f"His numbers have come against tougher defences than average ({1 - faced:.0%} stingier than a typical side), "
                             f"so there may be more to come.")
            starts = int(s_.get("starts", 0))
            subs_off = int(((g["minutes"] >= 45) & (g["minutes"] < 75)).sum())
            if starts >= 4 and subs_off >= max(2, starts // 2):
                lines.append(f"He’s often taken off early: {subs_off} of his {starts} starts ended before 75 minutes, which caps his minutes and his bonus.")
        if r["pos"] in (2, 3) and r.get("dc_games", 0) >= 3 and r.get("dc_hits", 0) >= 2:
            lines.append(f"DEFCON has been a steady source of points: {r['dc_hits']} of {r['dc_games']} full games over the line, "
                         f"averaging {r['dc90']:.1f} actions per 90.")
        if lines:
            player_ctx[pid] = lines[:5]
    return team_ctx, player_ctx


def tier(rank, n=20):
    return ("one of the best in the league" if rank <= 3 else "strong" if rank <= 7 else "around the middle"
            if rank <= 13 else "below average" if rank <= 17 else "one of the weakest in the league")


def returning_rivals(ds, rates, last_gw):
    """Players whose place is under threat from a fit regular coming back (v6.61). A returner is available, was a
    regular (1,800+ league minutes last season, or started 70%+ of this season's games before his absence), had an
    injury or doubt flag in the last eight gameweeks, has
    started at most two of his club's last five league games, and has played in its latest league or cup match. The
    players he threatens are team-mates at his position who expect to start (60+ chance 50%+) and either made way
    for him (went off as he came on, in a recent league or cup game) or were left out when he started. A warning
    only: the minutes model already reacts to crowded positions and cup minutes; lifting returners from last
    season's minutes made out-of-sample predictions worse, so it isn't done. {player id: {by, injury}}."""
    P = ds.players
    if P.empty or not len(ds.hist):
        return {}
    status = dict(zip(P["id"].astype(int), P["status"].fillna("a").astype(str))) if "status" in P else {}
    team = dict(zip(P["id"].astype(int), P["team"].astype(int)))
    pos = dict(zip(P["id"].astype(int), P["element_type"].astype(int)))
    name = dict(zip(P["id"].astype(int), P["web_name"]))
    pp = getattr(ds, "player_prior", {}) or {}
    h = ds.hist[ds.hist["event"] <= last_gw]
    mins = h.groupby(["element", "fixture"])["minutes"].sum().to_dict()
    starts = h.groupby(["element", "fixture"])["starts"].sum().to_dict()
    fx = ds.fixtures[ds.fixtures["finished"] & (ds.fixtures["event"] <= last_gw)].sort_values("kickoff")
    team_fx = {}
    for r in fx.itertuples():
        team_fx.setdefault(r.team_h, []).append(r.id)
        team_fx.setdefault(r.team_a, []).append(r.id)
    cm = getattr(ds, "cup_mins", None)
    cup = {}
    if cm is not None and len(cm):
        nxt = ds.fixtures.loc[~ds.fixtures["finished"] & ds.fixtures["kickoff"].notna(), "kickoff"]
        dl = pd.to_datetime(nxt, utc=True).min() if len(nxt) else None
        c = cm.assign(ko=pd.to_datetime(cm["kickoff"], utc=True))
        if dl is not None:
            c = c[c.ko < dl]
        cup = {m: dict(zip(g["player"].astype(int), g["minutes"])) for m, g in c.groupby("match")}
        cup_ko = c.groupby("match")["ko"].first().sort_values()
    snaps = ds.snaps[(ds.snaps["gw"] <= last_gw) & (ds.snaps["gw"] >= last_gw - 8)] if len(ds.snaps) else ds.snaps
    hurt = set(snaps.loc[snaps["status"].isin(["i", "d"]), "id"].astype(int)) if len(snaps) else set()
    started = lambda pid, f: starts.get((pid, f), 0) > 0 or mins.get((pid, f), 0) >= 60
    out = {}
    for pid, st in status.items():
        t, ps = team.get(pid), pos.get(pid)
        if st != "a" or t not in team_fx or ps is None:
            continue
        games = team_fx[t]
        last5 = games[-5:]
        if sum(started(pid, f) for f in last5) > 2:
            continue
        # his latest run of two or more league games without minutes, and his start rate in the eight before it
        zero = [mins.get((pid, f), 0) == 0 for f in games]
        end = len(games) - 1
        while end >= 0 and not zero[end]:
            end -= 1
        start_run = end
        while start_run > 0 and zero[start_run - 1]:
            start_run -= 1
        before = games[max(0, start_run - 8):start_run] if end >= 0 and end - start_run >= 1 else []
        rate_before = np.mean([started(pid, f) for f in before]) if len(before) >= 5 else 0.0
        regular = (pp.get(pid) or {}).get("mins", 0) >= 1800 or rate_before >= 0.7
        if not regular or pid not in hurt:
            continue
        # his recent appearances: league games and cup games where the club played
        apps = []
        for f in games[-3:]:
            m = mins.get((pid, f), 0)
            if m > 0:
                apps.append((f, m, lambda q, f=f: mins.get((q, f), 0), lambda q, f=f: started(q, f)))
        mates = [q for q in status if team.get(q) == t and pos.get(q) == ps and q != pid and status[q] == "a"]
        club_cups = [mt for mt in (cup_ko.index if cup else []) if pid in cup[mt] or any(q in cup[mt] for q in mates)]
        for mt in club_cups[-2:]:
            g = cup[mt]
            if (g.get(pid) or 0) > 0:
                apps.append((mt, g[pid], lambda q, g=g: g.get(q, 0) or 0, lambda q, g=g: (g.get(q, 0) or 0) >= 45))
        last_league = games[-1]
        back = mins.get((pid, last_league), 0) > 0 or bool(club_cups and (cup[club_cups[-1]].get(pid) or 0) > 0)
        if not apps or not back:
            continue
        threatened = {}
        for f, m, qm, qs in apps:
            for q in mates:
                r = rates.get(q) or {}
                if r.get("p60", 0) < 0.5:
                    continue
                if m >= 60 and qm(q) == 0:
                    threatened.setdefault(q, "out")       # left out when he started
                elif m < 60 and 30 <= qm(q) < 90 and abs(qm(q) + m - 90) <= 10:
                    threatened.setdefault(q, "sub")       # went off as he came on
        for q, why in threatened.items():
            out.setdefault(q, dict(by=_text(name.get(pid)), injury=pid in hurt, pos=ps, why=why))
    return out


def plain_summaries(ds, tm, ttab, rates, gws, proj_by_id):
    """'In plain terms' paragraphs: what a team's or player's numbers mean for FPL decisions."""
    ids = tm["ids"]
    names = dict(zip(ds.teams["id"], ds.teams["name"]))
    adj_att = {t: 1 + sorted(ids, key=lambda k: -tm["att"][k]).index(t) for t in ids}
    adj_def = {t: 1 + sorted(ids, key=lambda k: tm["dfn"][k]).index(t) for t in ids}
    up = ds.fixtures[~ds.fixtures["finished"] & ds.fixtures["event"].isin(gws)]
    run_f, run_a = {t: 0.0 for t in ids}, {t: 0.0 for t in ids}
    for r in up.itertuples():
        lh, la = fixture_lambdas(tm, r.team_h, r.team_a, gw=r.event)
        run_f[r.team_h] += lh; run_a[r.team_h] += la; run_f[r.team_a] += la; run_a[r.team_a] += lh
    ease_att = {t: 1 + sorted(ids, key=lambda k: -run_f[k]).index(t) for t in ids}     # 1 = most goals expected
    ease_def = {t: 1 + sorted(ids, key=lambda k: run_a[k]).index(t) for t in ids}      # 1 = fewest conceded
    run_word = lambda r: "very kind" if r <= 4 else "good" if r <= 8 else "average" if r <= 13 else "tough" if r <= 17 else "very tough"
    team_sum = {}
    for t in ids:
        a, d = adj_att[t], adj_def[t]
        implic = []
        if d <= 6:
            implic.append("their goalkeeper and defenders are among the best clean sheet bets")
        if a <= 6:
            implic.append("their main attackers are worth owning")
        if d >= 16:
            implic.append("attackers playing against them are worth targeting")
        if a >= 16:
            implic.append("defenders playing against them are good picks")
        if not implic:
            implic.append("their players are only worth picking when the fixtures line up")
        team_sum[t] = (f"In plain terms: {names[t]} are {tier(a)} going forward ({ordinal(a)} on the model’s rating) and "
                       f"{tier(d)} at the back ({ordinal(d)}). For FPL, that means {_list_names(implic)}. "
                       f"Over the next {len(gws)} gameweeks their fixtures are {run_word(ease_att[t])} for attackers "
                       f"({ordinal(ease_att[t])} for expected goals) and {run_word(ease_def[t])} for defenders "
                       f"({ordinal(ease_def[t])} for goals expected against).")
    pos_rank = {}
    for pos in (1, 2, 3, 4):
        pool = sorted([pid for pid, it in proj_by_id.items() if it["r"]["pos"] == pos and it["ep"]], key=lambda k: -proj_by_id[k]["ep"][0])
        for i, pid in enumerate(pool):
            pos_rank[pid] = (i + 1, len(pool))
    player_sum = {}
    mrisk = tm.get("mrisk") or {}
    if mrisk:
        print("Minutes risk flags:", ", ".join(f"{_text(ds.players.set_index('id').at[q, 'web_name'])} ({v['by']})" for q, v in mrisk.items()))
    last5 = {int(pid): [bool(a > 0 or b >= 60) for a, b in zip(g["starts"].tail(5), g["minutes"].tail(5))] for pid, g in ds.hist.groupby("element")}
    # each club's main goal threat: the biggest share of its expected goals among players who are fit or only a doubt, and expected to play 45+ minutes
    threat = {}
    for pid, it in proj_by_id.items():
        if str(it["p"].get("status", "a") or "a") in ("a", "d") and it["r"]["emins"] >= 45 and it["r"]["share_g"] > 0:
            t = int(it["p"]["team"])
            if t not in threat or it["r"]["share_g"] > proj_by_id[threat[t]]["r"]["share_g"]:
                threat[t] = pid
    player_sum = {}
    for pid, it in proj_by_id.items():
        r = it["r"]
        s_ = r.get("season") or {}
        by_hand = it.get("hand")
        if s_.get("mins", 0) < 270 or not it["ep"]:
            if by_hand:
                player_sum[pid] = hand_words(by_hand)
            continue
        pos = r["pos"]
        team = names.get(int(it["p"]["team"]), "his team")
        name, status = _text(it["p"].get("web_name")), str(it["p"].get("status", "a") or "a")
        bits, out_ = [], False
        if status != "a":
            line, out_ = news_line(name, status, it["p"].get("news"), [g for g, a in zip(gws, it["av"]) if a == 0] or gws[:1],
                                   back=bool(it["av"] and it["av"][0] > 0), late=bool(it["av"] and it["av"][0] <= RETURN_SHARE["due"]))
            if by_hand:                                    # the answer, not the flag, sets this week's minutes
                line = re.sub(r" (This week’s projection|The projection) allows for that\.$", "", line)
            bits.append("In plain terms: " + line)
            if status == "u":
                player_sum[pid] = bits[0]
                continue
        if threat.get(int(it["p"]["team"])) == pid:
            role = f"{team}’s main goal threat, taking {r['share_g']:.0%} of their expected goals when he plays"
        elif pos == 4:
            role = f"one of {team}’s forwards, taking {r['share_g']:.0%} of their expected goals when he plays"
        elif r["share_g"] >= 0.25:
            role = f"one of {team}’s biggest goal threats, taking {r['share_g']:.0%} of their expected goals when he plays"
        elif pos == 3 and r["share_a"] >= 0.15:
            role = f"one of {team}’s chief creators, with {r['share_a']:.0%} of their expected assists"
        elif pos == 3:
            role = f"a midfielder who chips in with {r['share_g']:.0%} of {team}’s expected goals"
        elif pos == 2 and (r.get("profile") or {}).get("setpiece", 0) >= 0.4 and r["share_g"] >= 0.05:
            role = f"a defender who carries a real goal threat from set pieces"
        elif pos == 2 and r["dc_hit"] >= 0.45:
            role = "a defender whose points come from clean sheets and DEFCON rather than goals"
        elif pos == 2:
            role = "a defender whose points depend mainly on clean sheets"
        else:
            role = "a goalkeeper whose points come from clean sheets and saves"
        bits.append(f"In plain terms: {name} is {role}." if status == "a" else f"He’s {role}.")
        if status == "a":
            bits.append(starts_line(s_, last5.get(pid, []), None if by_hand else r["p60"]))
            if not by_hand:
                bits.append(crowd_words(r.get("crowd"), r["p60"]))
        if by_hand:
            bits.append(hand_words(by_hand))
        mr = mrisk.get(pid) if status == "a" and not by_hand else None
        if mr:
            area = {1: "in goal", 2: "in defence", 3: "in midfield", 4: "up front"}[mr["pos"]]
            bits.append(f"Minutes risk: {mr['by']} is back {'from injury ' if mr['injury'] else ''}and competing for a place {area}.")
        avg = sum(it["ep"][:len(gws)]) / max(1, len(it["ep"][:len(gws)]))
        if status != "a" or (by_hand and by_hand["a"] != "start"):
            pass                # his numbers for this week are about the news, not the fixture
        elif it["next"] is None:
            bits.append(f"He has no match in GW{gws[0]}.")
        elif avg > 0.5:
            ch = it["ep"][0] / avg - 1
            bits.append("This week looks better than his average over the next six." if ch >= 0.12 else
                        "This week is weaker than his average over the next six, so he may be one to bench or rotate." if ch <= -0.12 else
                        "This week is about his normal level.")
        rk, n = pos_rank.get(pid, (None, None))
        if rk and not out_:
            bits.append((f"He’s the best {POS_NAME[pos][:-1]} this week on Lab points, out of {n}." if rk == 1 else
                         f"He’s the {ordinal(rk)}-best {POS_NAME[pos][:-1]} this week out of {n}, on Lab points.") if rk <= 15 else "")
        player_sum[pid] = " ".join(b for b in bits if b)
    return team_sum, player_sum

# ======================================================== trend spotter
def trend_signals(ds, tm, n_calls=3):
    """Forecast track record this season (calls made a few weeks ago against what happened) and each team's
    'surprise': how far its last two games beat what the model expected before each one."""
    fx = ds.fixtures
    done = fx[fx["finished"]]
    last = tm["last_gw"]
    models = {}

    def model_at(k):
        if k not in models:
            models[k] = team_model(SimpleNamespace(teams=ds.teams, fixtures=fx.assign(finished=fx["finished"] & (fx["event"] <= k)),
                                                   hist=ds.hist[ds.hist["event"] <= k], shots=ds.shots[ds.shots["event"] <= k],
                                                   team_prior=getattr(ds, "team_prior", {}), player_prior={}))
        return models[k]
    xg_for = lambda r, t: r.xg_h if r.team_h == t else r.xg_a
    surprise = {}
    for t in tm["ids"]:
        g = done[(done.team_h == t) | (done.team_a == t)].sort_values("event").tail(2)
        if len(g) < 2:
            continue
        diffs = []
        for r in g.itertuples():
            if r.event - 1 < 1:
                continue
            lh, la = fixture_lambdas(model_at(r.event - 1), r.team_h, r.team_a)
            d_ = xg_for(r, t) - (lh if r.team_h == t else la)
            if d_ == d_:          # skip matches whose xG isn't published yet (NaN)
                diffs.append(d_)
        if diffs:
            surprise[int(t)] = round(float(np.mean(diffs)), 3)
    calls = []
    for k in range(max(2, last - 5), last - 1):
        m = model_at(k)
        rows = []
        for t in m["ids"]:
            past = done[((done.team_h == t) | (done.team_a == t)) & (done.event <= k)].sort_values("event").tail(4)
            fut = done[((done.team_h == t) | (done.team_a == t)) & (done.event > k) & (done.event <= k + 4)]
            if len(past) < 3 or len(fut) < 2:
                continue
            l4 = float(np.mean([xg_for(r, t) for r in past.itertuples()]))
            pred = float(np.mean([fixture_lambdas(m, r.team_h, r.team_a)[0 if r.team_h == t else 1] for r in fut.itertuples()]))
            act = float(np.mean([xg_for(r, t) for r in fut.itertuples()]))
            rows.append(dict(t=int(t), made=k, last4=round(l4, 2), pred=round(pred, 2), actual=round(act, 2), games=int(len(fut))))
        rows.sort(key=lambda r: -(r["pred"] - r["last4"]))
        calls += [r for r in rows[:n_calls] if r["pred"] - r["last4"] >= 0.2]
    return surprise, calls


# ======================================================== live record
# The average manager's score. Each player counts for the share of teams that own him and would start him, plus his share of
# the armband (owners times how good a captain he looks). Kept in step with fieldEO() in site/index.html. Checked on 48
# gameweeks over two seasons: it came out 3.2 and 3.7 points low, mostly chips and late changes, so AVG_ADD goes on; with the
# other season's correction it was then out by about 7 points on average (guessing 50 every week: about 8).
AVG_ADD = 3.5


def average_team(players, i=0):
    """What the average manager's team is expected to score in the i-th coming gameweek, from data.json's players."""
    pts, cap, best = 0.0, 0.0, 0.0
    for p in players:
        e, own = p["ep"][i] or 0, float(p.get("own") or 0)
        pts += own / 100 / (1 + np.exp(-2 * (e - 2.6))) * e
        if p["pos"] > 1:
            w = own * np.exp(1.5 * e)
            cap, best = cap + w, best + w * e
    return round(float(pts + (best / cap if cap else 0) + AVG_ADD), 1)


def average_record(folder, real):
    """Gameweeks where the average score was forecast before the deadline, against what FPL reported."""
    out = []
    for g, was in sorted((real or {}).items()):
        f = Path(folder) / f"gw{g}.json" if folder else None
        said = json.loads(f.read_text()).get("avg") if f and f.exists() else None
        if said is not None:
            out.append(dict(gw=g, said=said, was=was))
    return out


MINUTES_FOLDER = Path(__file__).resolve().parents[1] / minutes_check.FOLDER


def hand_checks(ds, gws, folder=None, now=None):
    """The owner's answers that count for the coming gameweek: ({player id: answer}, [answers that don't, and why]).
    See minutes_check.py for the rules. A damaged file must never stop a run: the model's own minutes are used."""
    try:
        g = gws[0]
        saved = minutes_check.read(Path(folder or MINUTES_FOLDER) / f"gw{g}.json")
        if not saved:
            return {}, []
        dl = deadline_times(ds.fixtures, getattr(ds, "deadlines", None)).get(g)
        dates, wanted = upcoming_dates(ds, gws), {int(k) for k in saved.get("checks") or {}}
        plays = set(ds.fixtures.loc[(ds.fixtures["event"] == g) & ~ds.fixtures["finished"], ["team_h", "team_a"]].to_numpy().ravel())
        people = {int(p["id"]): dict(pos=int(p["element_type"]), st=_text(p.get("status")) or "a", news=_text(p.get("news")), added=_text(p.get("news_added")),
                                     out=availability(p, dates, gws[:1])[0] <= 0)
                  for p in ds.players.to_dict("records") if int(p["id"]) in wanted and int(p["team"]) in plays}
        on, off = minutes_check.standing(saved, g, SEASON, None if dl is None or pd.isna(dl) else dl.to_pydatetime(),
                                         (now or pd.Timestamp.now(tz="UTC")).to_pydatetime(), people)
        print(f"Minutes checked by hand: {len(on)} count for GW{g}" + (f", {len(off)} don't (" + "; ".join(f"{x['id']}: {x['why']}" for x in off) + ")" if off else ""))
        return on, off
    except Exception as e:  # noqa: BLE001
        print(f"::warning::Minutes checked by hand not used: {type(e).__name__}: {e}")
        return {}, []


def hand_model(it):
    """What the model alone had for a player checked by hand: chance of 60+ (fitness and rotation included), minutes, points."""
    r, rot, av = it["r"], (it["next"] or {}).get("rot_factor", 1.0), it["av"][0]
    return dict(p60=round(min(1.0, r["p60"] * av * rot), 3), m=round(r["emins"] * av * rot), ep=it["ep"][0])


def hand_blend(hand, alone):
    """Each answer mixed with what the model alone had for him (minutes_check.halfway)."""
    had = {pid: hand_model(alone[pid]) for pid in hand if pid in alone}
    return {pid: {**hand[pid], **minutes_check.halfway(hand[pid]["a"], int(alone[pid]["p"]["element_type"]), x["p60"], x["m"])} for pid, x in had.items()}


def hand_words(h):
    """The sentence on a player whose minutes were checked by hand."""
    day = pd.Timestamp(h["at"]).tz_convert("Europe/London").strftime("%-d %b")
    return f"Minutes checked by hand on {day}: " + {
        "start": f"he should start. We go halfway from our own estimate, which makes {h['m']} minutes.",
        "half": f"it’s about 50–50 whether he starts. We go halfway from our own estimate, which makes {h['m']} minutes.",
        "bench": f"he’s likely to be on the bench. We go halfway from our own estimate, which makes {h['m']} minutes." if h["m"] else "he’s likely to be on the bench, so we count no minutes.", "out": "he isn’t expected to play, so we count no minutes."}[h["a"]]


def hand_record(folder, ds):
    """Every answer that was published before a deadline, the model's own figures from the same run, and what happened, for
    research/minutes/report.md. Weeks when his club had two matches, or none, are left out: a chance of 60+ minutes is about
    one match. [chance of 60+, points] for each; was: [minutes, points]."""
    out = []
    try:
        done = ds.fixtures[ds.fixtures["finished"]]
        team, name = dict(zip(ds.players["id"], ds.players["team"])), dict(zip(ds.players["id"], ds.players["web_name"]))
        for f in sorted(Path(folder).glob("gw*.json"), key=lambda p: int(p.stem[2:])) if folder else []:
            snap = json.loads(f.read_text())
            g, hand = snap["gw"], snap.get("hand") or {}
            if not hand or not (done["event"] == g).any():
                continue
            actual, _ = actual_points(ds, g)
            for k, h in hand.items():
                pid, fx = int(k), ds.fixtures[(ds.fixtures["event"] == g)]
                games = fx[(fx["team_h"] == team.get(pid)) | (fx["team_a"] == team.get(pid))]
                if len(games) != 1 or not games["finished"].all():
                    continue
                was = [int(actual.at[pid, "mins"]), int(actual.at[pid, "pts"])] if pid in actual.index else [0, 0]
                out.append(dict(gw=g, id=pid, n=_text(name.get(pid)), a=h["a"], hand=[h["p60"], h["ep"]], model=[h["model"]["p60"], h["model"]["ep"]], was=was))
    except Exception as e:  # noqa: BLE001 - a report must never stop a run
        print("Record of minutes checked by hand not made:", e)
    return out


def write_snapshot(folder, data):
    """Save this run's projections for the coming gameweek. Runs after the deadline move on to the
    next gameweek, so the last file written before each deadline is the true forecast."""
    if not folder:
        return
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    g = data["meta"]["gws"][0]
    snap = dict(gw=g, saved=data["meta"]["generated"], model=data["meta"].get("model_version"), avg=average_team(data["players"]),
                proj={p["id"]: [p["ep"][0], p["fpl_ep"], (p.get("sim") or {}).get("haul")] for p in data["players"]})
    # `proj` is what the site showed. If minutes were checked by hand, the model's own figures are kept beside it.
    by_hand = {p["id"]: {**p["hand"], "ep": p["ep"][0]} for p in data["players"] if p.get("hand")}
    if by_hand:
        snap.update(hand=by_hand, moved=data["meta"]["hand"]["moved"])
    (folder / f"gw{g}.json").write_text(json.dumps(snap, separators=(",", ":")))
    try:
        save_odds_record(folder, data)
    except Exception as e:  # noqa: BLE001 - a record for later study must never cost the snapshot or the run
        print("Odds record not saved:", e)


def save_odds_record(folder, data, now=None):
    """Our own record of the odds behind the coming gameweek's projections, in odds_gwN.json: per match, the goals and
    result chances they implied (no prices), how many bookmakers, when, and our model's own goals at that moment. The last
    save before the deadline stands. Once enough weeks are in, the bookmakers' weight can be fitted on this record instead
    of football-data.co.uk's closing odds. A match this run has no odds for keeps the figures saved earlier, with their time.
    `first` holds the first figures saved for each match, so the page can say which way the odds have moved."""
    m, g = data["meta"], data["meta"]["gws"][0]
    now = pd.Timestamp.now(tz="UTC") if now is None else now
    dl = next((pd.Timestamp(d["at"]) for d in m.get("deadlines") or [] if d["gw"] == g), None)
    if dl is None or now >= dl:
        print(f"Odds record: GW{g}'s deadline {'is not known' if dl is None else 'has passed'}, nothing saved")
        return None
    path = Path(folder) / f"odds_gw{g}.json"
    try:
        old = {(x["h"], x["a"]): x for x in json.loads(path.read_text())["matches"]}
    except (OSError, ValueError, KeyError, TypeError):
        old = {}
    rows = []
    for f in data["fixtures"]:
        if f["gw"] != g:
            continue
        b = f.get("book")
        if b:
            row = dict(h=f["h"], a=f["a"], ko=f.get("ko"), at=m["generated"], lh=b["lh"], la=b["la"], ph=b["ph"], pd=b["pd"], pa=b["pa"],
                       n=b.get("n"), src=b["src"], mh=f["mh"], ma=f["ma"])
            was = old.get((f["h"], f["a"])) or row
            row["first"] = was.get("first") or {k: was.get(k) for k in ("at", "ph", "pd", "pa", "lh", "la", "n", "src")}
            rows.append(row)
        elif (f["h"], f["a"]) in old:
            rows.append(old[(f["h"], f["a"])])
    if not rows:
        return None
    path.write_text(json.dumps(dict(gw=g, saved=m["generated"], deadline=dl.isoformat(), model=m.get("model_version"),
                                    weight=(m.get("odds") or {}).get("weight"), matches=rows), separators=(",", ":")))
    print(f"Odds record: {len(rows)} GW{g} matches saved")
    return rows


def add_first_odds(folder, data):
    """Put the first bookmaker figures we saved for each match of the coming gameweek beside today's, as book.was =
    {at, ph, pd, pa}. Left out when today's are the first, or when they came from somewhere else (two different sets of
    bookmakers can differ without the odds having moved). Returns how many were added; never fails a run."""
    try:
        g, n = data["meta"]["gws"][0], 0
        path = Path(folder or "") / f"odds_gw{g}.json"
        if not folder or not path.exists():
            return 0
        first = {(x["h"], x["a"]): x["first"] for x in json.loads(path.read_text())["matches"] if x.get("first")}
        source = lambda s: str(s or "").split(" (")[0]          # "The Odds API (21 bookmakers)": the count can change
        for f in data["fixtures"]:
            w, b = first.get((f["h"], f["a"])) if f["gw"] == g else None, f.get("book")
            if w and b and w["at"] != data["meta"]["generated"] and source(w.get("src")) == source(b.get("src")) and None not in (w["ph"], w["pd"], w["pa"]):
                b["was"] = {k: w[k] for k in ("at", "ph", "pd", "pa")}
                n += 1
        return n
    except Exception as e:  # noqa: BLE001
        print("First odds not added:", e)
        return 0


def live_record(folder, ds):
    if not folder or not Path(folder).exists():
        return dict(summary={}, weeks=[])
    pos_of = dict(zip(ds.players["id"], ds.players["element_type"]))
    name_of = dict(zip(ds.players["id"], ds.players["web_name"]))
    last = int(ds.fixtures.loc[ds.fixtures["finished"], "event"].max())
    weeks = []
    for f in sorted(Path(folder).glob("gw*.json"), key=lambda p: int(p.stem[2:])):
        snap = json.loads(f.read_text())
        k = snap["gw"]
        if k > last:
            continue
        actual, played_teams = actual_points(ds, k)
        team_of = dict(zip(ds.players["id"], ds.players["team"]))
        avg = simple_average(at_cutoff(ds, k - 1))
        rows = []
        for pid, (ours, fpl, haul) in snap["proj"].items():
            pid = int(pid)
            if team_of.get(pid) not in played_teams:
                continue
            a = actual.loc[pid] if pid in actual.index else None
            rows.append(dict(id=pid, n=_text(name_of.get(pid)), pos=int(pos_of.get(pid, 3)), ours=ours, fpl=fpl,
                             avg=avg.get(pid, 0.0), pts=float(a["pts"]) if a is not None else 0.0, mins=float(a["mins"]) if a is not None else 0.0))
        if rows:
            week, _ = score_week(pd.DataFrame(rows), k)
            week["saved"] = snap["saved"]
            if snap.get("hand"):         # these count as published; what the model alone had is there to compare
                own = {**{int(k): v for k, v in (snap.get("moved") or {}).items()}, **{int(k): v["model"]["ep"] for k, v in snap["hand"].items()}}
                week.update(hand=len(snap["hand"]), mae_model=score_week(pd.DataFrame([{**x, "ours": own.get(x["id"], x["ours"])} for x in rows]), k)[0]["mae"])
            week["model"] = snap.get("model") or "2026.12-a"     # snapshots before v6.61 didn't record it
            weeks.append(week)
    return dict(summary=summarise(weeks), weeks=weeks)


# ============================================================ insights
def player_form(ds, n=8):
    out = {}
    names = dict(zip(ds.teams["id"], ds.teams["short_name"]))
    for pid, g in ds.hist.groupby("element"):
        g = g.tail(n)
        # [gw, opponent, home, minutes, xG, xA, FPL points, started, goals, assists, touches, passes, box touches]
        num_ = lambda v: None if v is None or pd.isna(v) else int(v)
        out[int(pid)] = [[int(r.event), names.get(r.opp, "?"), int(r.was_home), int(r.minutes), round(float(r.xg), 2),
                          round(float(r.xa), 2), int(r.event_points), int(r.starts > 0 or r.minutes >= 60),
                          int(r.goals_scored), int(r.assists), num_(getattr(r, "touches", None)),
                          num_(getattr(r, "accurate_passes", None)), num_(getattr(r, "touches_opposition_box", None))] for r in g.itertuples()]
    return out


def team_extras(ds, tm):
    """Per team: recent form, finishing and goalkeeping luck, and who takes the set pieces."""
    out = {}
    m = tm["m"]
    names = dict(zip(ds.teams["id"], ds.teams["short_name"]))
    sh = ds.shots
    recent_fx = {}
    for t in tm["ids"]:
        H, A = m[m.h == t], m[m.a == t]
        rows = sorted([(r.ev, names[r.a], 1, r.xh, r.xa, r.gh, r.ga) for r in H.itertuples()] +
                      [(r.ev, names[r.h], 0, r.xa, r.xh, r.ga, r.gh) for r in A.itertuples()])
        recent_fx[t] = set(H.id) | set(A.id)
        gf = sum(x[5] for x in rows); ga = sum(x[6] for x in rows)
        xgf = sum(x[3] for x in rows); xga = sum(x[4] for x in rows)
        h = ds.hist[ds.hist.team == t]
        tsh = sh[sh.team == t]
        pens = tsh[tsh.sit == "pen"].groupby("player").size()
        fk = tsh[tsh.raw == "free-kick"].groupby("player").size()
        pl = ds.players[ds.players.team == t]
        order = lambda col: [int(x) for x in pl.sort_values(col)[pl.sort_values(col)[col].notna()]["id"].head(2)] \
            if col in pl else []
        out[t] = dict(
            form=[[int(x[0]), x[1], x[2], round(float(x[3]), 2), round(float(x[4]), 2), int(x[5]), int(x[6])] for x in rows[-8:]],
            results=[[int(x[0]), x[1], x[2], round(float(x[3]), 2), round(float(x[4]), 2), int(x[5]), int(x[6])] for x in rows],
            luck=dict(gf=int(gf), xgf=round(float(xgf), 1), ga=int(ga), xga=round(float(xga), 1)),
            sp=dict(
                pens=[[int(pid), int(v)] for pid, v in pens.sort_values(ascending=False).head(3).items() if pd.notna(pid)],
                fk=[[int(pid), int(v)] for pid, v in fk.sort_values(ascending=False).head(3).items() if pd.notna(pid)],
                order=dict(pen=order("penalties_order"), corner=order("corners_and_indirect_freekicks_order"),
                           fk=order("direct_freekicks_order")),
            ),
        )
    return out


# ============================================================ your team
def import_team(team_id, next_gw):
    """Your squad, bank, free transfers and chips from the official FPL API (public endpoints)."""
    try:
        import requests
        s = fpl_session()
        get = lambda path: s.get(f"{API}/{path}", timeout=20).json()
        entry = get(f"entry/{team_id}/")
        history = get(f"entry/{team_id}/history/")
    except Exception as e:  # noqa: BLE001
        print("Could not import team:", e)
        return None
    my = team_from_api(team_id, next_gw, entry, history, lambda gw: get(f"entry/{team_id}/event/{gw}/picks/"))
    if my:
        my["first_name"] = entry.get("player_first_name")
        my["overall_rank"] = entry.get("summary_overall_rank")
    try:
        transfers = get(f"entry/{team_id}/transfers/")
        picks = {}
        for row in history.get("current", []):
            try:
                picks[row["event"]] = get(f"entry/{team_id}/event/{row['event']}/picks/")
            except Exception:  # noqa: BLE001
                pass
        my["raw"] = dict(history=history, transfers=transfers, picks=picks)
    except Exception as e:  # noqa: BLE001
        print("Could not load transfer history:", e)
    return my


def selling_prices(raw, ds, ids):
    """FPL selling price for each player you own: what you paid plus half of any rise, rounded down to £0.1m.
    Purchase price comes from your transfer history, or the price when he first appears in your team."""
    now = dict(zip(ds.players["id"], ds.players["now_cost"]))
    snaps = ds.snaps.dropna(subset=["now_cost"]) if "now_cost" in ds.snaps else pd.DataFrame()
    price_at = {(int(r.id), int(r.gw)): float(r.now_cost) for r in snaps.itertuples()} if len(snaps) else {}
    bought = {}
    for t in sorted(raw.get("transfers", []), key=lambda t: (t["event"], t.get("time", ""))):
        bought[t["element_in"]] = t.get("element_in_cost", 0) / 10
    first_seen = {}
    for gw, pk in sorted(raw.get("picks", {}).items(), key=lambda kv: int(kv[0])):
        for p in pk.get("picks", []):
            first_seen.setdefault(p["element"], int(gw))
    out = {}
    for pid in ids:
        cur = now.get(pid)
        if cur is None:
            continue
        paid = bought.get(pid)
        if paid is None and pid in first_seen:
            g = first_seen[pid]
            paid = price_at.get((pid, g - 1)) or price_at.get((pid, g))
        if paid is None:
            continue
        sell = cur if cur <= paid else paid + math.floor(round((cur - paid) * 10) / 2) / 10
        out[int(pid)] = round(sell, 1)
    return out


def decisions_vs_luck(raw, ds, stack_rows):
    """Split your season into decisions and luck. For each gameweek: what your starting XI was expected to score,
    using the model's projection made before that deadline (rebuilt from the data available then), against what
    it scored; the same for your captain against the best-projected option in your XI, and for each transfer."""
    if not raw or not stack_rows:
        return None
    ours = {(int(r[0]), int(r[6])): float(r[1]) for r in stack_rows}
    proj_gws = {int(r[0]) for r in stack_rows}
    pts = ds.hist.groupby(["element", "event"])["event_points"].sum().to_dict()
    name = dict(zip(ds.players["id"], ds.players["web_name"]))
    last = int(ds.fixtures.loc[ds.fixtures["finished"], "event"].max()) if ds.fixtures["finished"].any() else 0
    chips = {c["event"]: c["name"] for c in raw.get("history", {}).get("chips", [])}
    weeks = []
    for gw, pk in sorted(raw.get("picks", {}).items(), key=lambda kv: int(kv[0])):
        gw = int(gw)
        if gw > last or gw not in proj_gws:
            continue
        xi = [p for p in pk.get("picks", []) if p.get("multiplier", 0) > 0]
        if not xi:
            continue
        exp = sum(ours.get((gw, p["element"]), 0.0) * p["multiplier"] for p in xi)
        act = sum(pts.get((p["element"], gw), 0) * p["multiplier"] for p in xi)
        cap = next((p for p in xi if p.get("is_captain")), None)
        row = dict(gw=gw, exp=round(exp, 1), act=int(act), chip=chips.get(gw))
        if cap:
            extra = (cap.get("multiplier", 2) or 2) - 1
            best = max(xi, key=lambda p: ours.get((gw, p["element"]), 0.0))
            ce, be = ours.get((gw, cap["element"]), 0.0), ours.get((gw, best["element"]), 0.0)
            row.update(cap=name.get(cap["element"], ""), cap_exp=round(ce * extra, 1), cap_act=int(pts.get((cap["element"], gw), 0) * extra),
                       cap_best=name.get(best["element"], ""), cap_cost=round((be - ce) * extra, 1))
        weeks.append(row)
    trs = []
    tr = sorted(raw.get("transfers", []), key=lambda t: (t["event"], t.get("time", "")))
    for k, t in enumerate(tr):
        gw, pin, pout = t["event"], t["element_in"], t["element_out"]
        if chips.get(gw) in ("wildcard", "freehit") or gw not in proj_gws:
            continue
        end = next((u["event"] - 1 for u in tr[k + 1:] if u["element_out"] == pin and chips.get(u["event"]) != "freehit"), last)      # as in season_audit
        span = [g for g in range(gw, end + 1) if g <= last and g in proj_gws and chips.get(g) != "freehit"]
        if not span:
            continue
        e = sum(ours.get((g, pin), 0.0) - ours.get((g, pout), 0.0) for g in span)
        a = sum(pts.get((pin, g), 0) - pts.get((pout, g), 0) for g in span)
        trs.append(dict(gw=gw, inn=name.get(pin, ""), out=name.get(pout, ""), weeks=len(span), exp=round(e, 1), act=int(a)))
    if not weeks:
        return None
    sm = lambda rows, k: round(sum(r.get(k, 0) or 0 for r in rows), 1)
    return dict(weeks=weeks, transfers=trs, first_gw=weeks[0]["gw"], summary=dict(
        exp=sm(weeks, "exp"), act=sm(weeks, "act"), cap_exp=sm(weeks, "cap_exp"), cap_act=sm(weeks, "cap_act"),
        cap_cost=sm(weeks, "cap_cost"), tr_exp=sm(trs, "exp"), tr_act=sm(trs, "act"), n=len(weeks), tr_n=len(trs)))


def season_history(ds, stack_rows):
    """What the app needs to review ANY manager's season on their own device (v6.49): each player's points and
    price by gameweek, and the model's pre-deadline projection for each gameweek (this season's backtest). Arrays run
    from GW1; null where there's nothing. Prices in £m, as FPL charged them at each deadline."""
    last = int(ds.fixtures.loc[ds.fixtures["finished"], "event"].max()) if ds.fixtures["finished"].any() else 0
    n = max(last, 1)
    pts_t = ds.hist.groupby(["element", "event"])["event_points"].sum()
    pts, price, proj = {}, {}, {}
    for (pid, gw), v in pts_t.items():
        if 1 <= int(gw) <= n:
            pts.setdefault(str(int(pid)), [None] * n)[int(gw) - 1] = int(v)
    snaps = ds.snaps.dropna(subset=["now_cost"]) if "now_cost" in ds.snaps else pd.DataFrame()
    for r in snaps.itertuples():
        g = int(r.gw)
        if 1 <= g <= n + 1:
            price.setdefault(str(int(r.id)), [None] * (n + 1))[g - 1] = round(float(r.now_cost), 1)
    for r in stack_rows:
        g, pid = int(r[0]), int(r[6])
        if 1 <= g <= n:
            proj.setdefault(str(pid), [None] * n)[g - 1] = round(float(r[1]), 2)
    return dict(last=last, pts=pts, price=price, proj=proj)


def season_audit(raw, ds):
    """How your decisions have worked out: every transfer against keeping the player, every captain
    against the best option in your XI, points left on the bench, and rank week by week."""
    if not raw:
        return None
    pts = ds.hist.groupby(["element", "event"])["event_points"].sum().to_dict()
    name = dict(zip(ds.players["id"], ds.players["web_name"]))
    last = int(ds.fixtures.loc[ds.fixtures["finished"], "event"].max()) if ds.fixtures["finished"].any() else 0
    hist = sorted(raw.get("history", {}).get("current", []), key=lambda r: r["event"])
    chips = {c["event"]: c["name"] for c in raw.get("history", {}).get("chips", [])}
    hits = {r["event"]: int(r.get("event_transfers_cost", 0)) for r in hist}
    n_by_gw = {}
    tr = sorted(raw.get("transfers", []), key=lambda t: (t["event"], t.get("time", "")))
    for t in tr:
        n_by_gw[t["event"]] = n_by_gw.get(t["event"], 0) + 1
    rows = []
    for k, t in enumerate(tr):
        gw, pin, pout = t["event"], t["element_in"], t["element_out"]
        if chips.get(gw) in ("wildcard", "freehit"):
            continue
        # a Free Hit's moves undo themselves, so they never end an earlier signing, and that week is left out of the count
        end = next((u["event"] - 1 for u in tr[k + 1:] if u["element_out"] == pin and chips.get(u["event"]) != "freehit"), last)
        weeks = [g for g in range(gw, end + 1) if g <= last and chips.get(g) != "freehit"]
        a = sum(pts.get((pin, g), 0) for g in weeks)
        b = sum(pts.get((pout, g), 0) for g in weeks)
        cost = hits.get(gw, 0) / max(1, n_by_gw.get(gw, 1))
        rows.append(dict(gw=gw, inn=name.get(pin, str(pin)), out=name.get(pout, str(pout)), pin=pin, pout=pout,
                         weeks=len(weeks), pts_in=int(a), pts_out=int(b), hit=round(cost, 1), net=round(a - b - cost, 1),
                         price_in=t.get("element_in_cost", 0) / 10, price_out=t.get("element_out_cost", 0) / 10))
    caps = []
    for gw, pk in sorted(raw.get("picks", {}).items(), key=lambda kv: int(kv[0])):
        gw = int(gw)
        if gw > last:
            continue
        picks = pk.get("picks", [])
        xi = [p for p in picks if p.get("multiplier", 0) > 0]
        cap = next((p for p in picks if p.get("is_captain")), None)
        if not cap or not xi:
            continue
        mult = cap.get("multiplier", 2) or 2
        cpts = pts.get((cap["element"], gw), 0)
        best = max(xi, key=lambda p: pts.get((p["element"], gw), 0))
        bpts = pts.get((best["element"], gw), 0)
        caps.append(dict(gw=gw, cap=name.get(cap["element"], ""), cap_pts=int(cpts), mult=int(mult),
                         best=name.get(best["element"], ""), best_pts=int(bpts), lost=int((bpts - cpts) * (mult - 1))))
    weeks = [dict(gw=r["event"], pts=r.get("points"), total=r.get("total_points"), rank=r.get("overall_rank"),
                  gw_rank=r.get("rank"), bench=r.get("points_on_bench"), hits=r.get("event_transfers_cost"),
                  chip=chips.get(r["event"])) for r in hist]
    done_tr = [r for r in rows if r["weeks"] >= 1]
    return dict(
        transfers=rows, captains=caps, weeks=weeks,
        summary=dict(
            transfers=len(done_tr), net=round(sum(r["net"] for r in done_tr), 1),
            good=sum(1 for r in done_tr if r["net"] > 0), hits=int(sum(hits.values())),
            cap_best=sum(1 for c in caps if c["lost"] == 0), cap_n=len(caps), cap_lost=int(sum(c["lost"] for c in caps)),
            bench=int(sum((w["bench"] or 0) for w in weeks)),
            best_rank=min((w["rank"] for w in weeks if w["rank"]), default=None),
        ),
    )


def team_from_api(team_id, next_gw, entry, history, picks_for):
    chips = {c["event"]: c["name"] for c in history.get("chips", [])}
    cur = entry.get("current_event") or next_gw - 1
    pick_gw = cur - 1 if chips.get(cur) == "freehit" else cur      # a Free Hit squad reverts afterwards
    picks = picks_for(pick_gw)
    latest = picks_for(cur) if pick_gw != cur else picks
    ft = 1
    for k, row in enumerate(sorted(history.get("current", []), key=lambda x: x["event"])):
        ev = row["event"]
        if k == 0:      # the manager's first gameweek (GW1, or later for late joiners)
            ft = 1
            continue
        if chips.get(ev) in ("wildcard", "freehit"):
            continue    # a chip week keeps the free transfers you had, without the usual extra one
        ft = min(5, max(0, ft - int(row.get("event_transfers", 0))) + 1)
    half = (1, 19) if next_gw <= 19 else (20, 38)
    used = {name for ev, name in chips.items() if half[0] <= ev <= half[1]}
    names = {"wildcard": "Wildcard", "freehit": "Free Hit", "bboost": "Bench Boost", "3xc": "Triple Captain"}
    eh = latest.get("entry_history", {})
    return dict(
        id=int(team_id), team=entry.get("name"), manager=f"{entry.get('player_first_name', '')} {entry.get('player_last_name', '')}".strip(),
        ids=[int(p["element"]) for p in sorted(picks.get("picks", []), key=lambda p: p["position"])],
        bank=round(eh.get("bank", entry.get("last_deadline_bank", 0)) / 10, 1), ft=ft, gw=cur,
        rank=entry.get("summary_overall_rank"), points=entry.get("summary_overall_points"),
        chips={k: k not in used for k in names}, chip_names=names, half_ends=half[1],
    )


# ====================================================== last season priors
PREV_SEASON = "2025-2026"
PROMOTED_PRIOR = (0.85, 1.18)
ELO_K = 0.0012


def season_rating(prev):
    """Last season's attack and defence for each club, every match counting the same and no starting point of its own."""
    global TEAM_DECAY, TEAM_PRIOR_MATCHES
    shipped, was = (TEAM_DECAY, TEAM_PRIOR_MATCHES), getattr(prev, "team_prior", {})
    TEAM_DECAY, TEAM_PRIOR_MATCHES, prev.team_prior = 1.0, 0.01, {}
    try:
        return team_model(prev)
    finally:
        (TEAM_DECAY, TEAM_PRIOR_MATCHES), prev.team_prior = shipped, was


def build_priors(ds, prev, elo=None):
    """Team and player starting points from last season (and ClubElo), so early weeks and new
    arrivals aren't judged on a handful of matches."""
    tm_prev = team_model(prev)
    rates_prev = player_model(prev, tm_prev)
    prev_code = {int(i): int(c) for c, i in prev.code2id.items()}
    cur_id = {int(c): int(i) for c, i in ds.code2id.items()}
    team_prior = {}
    for pid_t, code in prev_code.items():
        if code in cur_id:
            a, d = tm_prev["att"][pid_t], tm_prev["dfn"][pid_t]
            team_prior[cur_id[code]] = (a ** 0.7, d ** 0.7)        # regress a third of the way to average
    for t in ds.teams["id"].astype(int):
        team_prior.setdefault(int(t), PROMOTED_PRIOR)
    if USE_TEAM_START:
        full = season_rating(prev)
        was = {cur_id[c]: i for i, c in prev_code.items() if c in cur_id}
        (la, ba, pa), (ld, bd, pd_) = TEAM_START["att"], TEAM_START["dfn"]
        team_prior = {t: (math.exp(la + ba * math.log(full["att"][was[t]])), math.exp(ld + bd * math.log(full["dfn"][was[t]])))
                      if t in was else (math.exp(la + pa), math.exp(ld + pd_)) for t in map(int, ds.teams["id"])}
    if elo:
        mean = np.mean(list(elo.values()))
        for t, e in elo.items():
            ea, ed = math.exp(ELO_K * (e - mean)), math.exp(-ELO_K * (e - mean))
            a0, d0 = team_prior.get(t, (1.0, 1.0))
            team_prior[t] = (math.sqrt(a0 * ea), math.sqrt(d0 * ed))
    code_of_prev = dict(zip(prev.players["id"], prev.players["player_code"]))
    team_code_prev = dict(zip(prev.players["id"], prev.players["team_code"]))
    by_code = {}
    for pid, r in rates_prev.items():
        if r["season"] and r["season"]["mins"] >= 900:
            by_code[int(code_of_prev[pid])] = (r, team_code_prev.get(pid))
    player_prior = {}
    for p in ds.players.itertuples():
        hit = by_code.get(int(p.player_code))
        if not hit:
            continue
        r, old_team = hit
        same_team = old_team == p.team_code
        mix = (lambda v, d: v) if same_team else (lambda v, d: 0.5 * v + 0.5 * d)
        pos = int(p.element_type)
        if r["pos"] != pos:
            continue
        player_prior[int(p.id)] = dict(
            share_g=mix(r["share_own"], SHARE_PRIOR["g"][pos]), share_a=mix(r["share_a"], SHARE_PRIOR["a"][pos]),
            dc_hit=r["dc_hit"] if pos in DEFCON_THRESHOLD else None, dc_n=r["dc_n"], dc_90s=r["dc_90s"], bonus90=r["bonus_own"], profile=r["profile"],
            mins=r["season"]["mins"], same_team=same_team, n60=r["n60"], m60=r["own60"])
    ds.team_prior, ds.player_prior = team_prior, player_prior
    return tm_prev


def fetch_elo(teams, day=None):
    """Club Elo ratings from api.clubelo.com (free). Elo updates after every result, so it is current-season information."""
    import io
    last = None
    days = [day] if day else [dt.date.today().isoformat(), (dt.date.today() - dt.timedelta(days=1)).isoformat()]
    for d in days:
        for scheme in ("https", "http"):
            try:
                r = fpl_session().get(f"{scheme}://api.clubelo.com/{d}", timeout=25)
                if not r.ok:
                    last = f"HTTP {r.status_code} from api.clubelo.com"
                    continue
                df = pd.read_csv(io.StringIO(r.text))
                look = team_lookup(teams)
                out = {}
                for row in df.itertuples():
                    t = look.get(_team_key(row.Club)) or look.get(_team_key(TEAM_ALIASES.get(_team_key(row.Club), "")))
                    if t and row.Country == "ENG":
                        out[t] = float(row.Elo)
                if len(out) >= 15:
                    try:
                        cache = Path(__file__).resolve().parents[1] / "site" / "history" / "elo_last.json"
                        cache.parent.mkdir(parents=True, exist_ok=True)
                        cache.write_text(json.dumps({"date": d, "elo": out}))
                    except Exception:  # noqa: BLE001
                        pass
                    return out
                last = f"only matched {len(out)} of 20 teams (club names may have changed)"
            except Exception as e:  # noqa: BLE001
                last = f"{type(e).__name__}: {e}"
    cache = Path(__file__).resolve().parents[1] / "site" / "history" / "elo_last.json"
    if cache.exists():
        try:
            saved = json.loads(cache.read_text())
            age = (dt.date.today() - dt.date.fromisoformat(saved["date"])).days
            if age <= 14 and len(saved["elo"]) >= 15:
                note_source("ClubElo ratings", f"{last}; using the ratings saved on {saved['date']} instead")
                fetch_elo.from_cache = saved["date"]
                return {int(k): v for k, v in saved["elo"].items()}
        except Exception:  # noqa: BLE001
            pass
    note_source("ClubElo ratings", last or "no data returned")
    return {}


# ============================================================ football-data.co.uk (referees, cards, closing odds)
# The engine never downloads from football-data.co.uk. Its owner allows light automated use only (twice a week at most),
# so engine/football_data.py does it as a separate step, keeps the count, and saves the few figures worked out from the
# files in FD_STORE. Everything here reads that store. No raw files or prices are kept.
FD_STORE = Path(__file__).resolve().parents[1] / "research" / "football-data" / "derived.json"
FD_SEASON = "https://www.football-data.co.uk/mmz4281/{code}/E0.csv"
FD_ODDS_DAYS = 4          # odds from the last download count for this long, and only for matches still to come
FD_REFS_DAYS = 8          # a referee appointment lasts longer: it only changes if he drops out
REF_PRIOR_MATCHES = 8
PEN_XG = 0.76


def season_code(season):      # "2026-2027" -> "2627"
    a, b = season.split("-")
    return a[2:] + b[2:]


def fd_store(path=None):
    """The saved figures, or an empty store. A missing or damaged file must never stop a run."""
    try:
        got = json.loads(Path(path or FD_STORE).read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError) as e:
        print(f"No saved football-data.co.uk figures ({type(e).__name__})")
        return {}


def fd_season_rows(df):
    """What we keep from a season file: per match, the referee, cards and fouls, and the goals the closing odds implied."""
    if df is None or df.empty or not {"HomeTeam", "AwayTeam", "FTHG"} <= set(df.columns):
        return []
    num = lambda r, c: float(np.nan_to_num(pd.to_numeric(r.get(c), errors="coerce")))
    out = []
    for r in df.to_dict("records"):
        if pd.isna(r.get("FTHG")) or not _text(r.get("HomeTeam")) or not _text(r.get("AwayTeam")):
            continue
        lam = closing_lambdas(r)
        out.append(dict(d=_text(r.get("Date")), h=_text(r["HomeTeam"]), a=_text(r["AwayTeam"]), ref=_text(r.get("Referee")).strip(),
                        yel=num(r, "HY") + num(r, "AY"), red=num(r, "HR") + num(r, "AR"), fouls=num(r, "HF") + num(r, "AF"),
                        **(dict(lh=round(lam[0], 3), la=round(lam[1], 3)) if lam else {})))
    return out


def load_results_file(season, cache, store=None):
    """A season's saved rows. A developer's --cache folder may still hold the raw file from before December 2026: it's
    used if it has more matches. Nothing is ever downloaded here."""
    rows = (((store or {}).get("seasons") or {}).get(season) or {}).get("rows") or []
    raw = Path(cache) / (hashlib.md5(FD_SEASON.format(code=season_code(season)).encode()).hexdigest() + ".csv") if cache else None
    if raw and raw.exists():
        try:
            old = fd_season_rows(pd.read_csv(raw))
            rows = old if len(old) > len(rows) else rows
        except (ValueError, OSError) as e:       # an empty or cut-off file
            print("Cached season file not readable:", e)
    return rows


def match_results_file(rows, ds):
    """Join a season's saved rows to our fixtures by home and away team."""
    look = team_lookup(ds.teams)
    pair_to_fix = {(r.team_h, r.team_a): r.id for r in ds.fixtures.itertuples()}
    out = {}
    for r in rows:
        fid = pair_to_fix.get((look.get(_team_key(r.get("h"))), look.get(_team_key(r.get("a")))))
        if fid:
            out[fid] = r
    return out


def referee_table(seasons):
    """Penalties, cards and fouls per game for each referee, from shot data and football-data.co.uk's match records.
    seasons: list of (ds, joined_rows) pairs."""
    rows = []
    for ds, joined in seasons:
        pens = ds.shots[ds.shots["pen"]].groupby("fixture").size().to_dict() if len(ds.shots) else {}
        for fid, r in joined.items():
            if r.get("ref"):
                rows.append(dict(ref=r["ref"], pens=pens.get(fid, 0), yel=r["yel"], red=r["red"], fouls=r["fouls"]))
    if not rows:
        return {}, None
    df = pd.DataFrame(rows)
    league = dict(pens=df.pens.mean(), yel=df.yel.mean(), red=df.red.mean(), fouls=df.fouls.mean())
    out = {}
    for ref, g in df.groupby("ref"):
        n = len(g)
        out[ref] = dict(n=n, **{k: round((g[k].sum() + REF_PRIOR_MATCHES * league[k]) / (n + REF_PRIOR_MATCHES), 3)
                                for k in ("pens", "yel", "red", "fouls")},
                        raw_pens=int(g.pens.sum()))
    return out, {k: round(v, 3) for k, v in league.items()}


def saved_referees(store):
    """The referee table from before the store held any matches (made from our own published figures, December 2026)."""
    t = (store or {}).get("referee_table") or {}
    return {r["name"]: {k: v for k, v in r.items() if k != "name"} for r in t.get("rows") or []}, t.get("league")


def fd_coming(store, teams, kickoffs, max_days, now=None):
    """Rows from the last fixtures file for matches still to be played: {(home id, away id): row}. Left out once the
    download is older than max_days, or when the match has been moved since (its date is over a day out)."""
    c = (store or {}).get("coming") or {}
    now = pd.Timestamp.now(tz="UTC") if now is None else now
    try:
        age = now - pd.Timestamp(c["fetched"])
    except (KeyError, ValueError, TypeError):
        return {}
    if not pd.Timedelta(-1, unit="h") <= age <= pd.Timedelta(max_days, unit="D"):
        return {}
    look, out = team_lookup(teams), {}
    for r in c.get("rows") or []:
        pair = look.get(_team_key(r.get("h"))), look.get(_team_key(r.get("a")))
        ko, day = kickoffs.get(pair), pd.to_datetime(r.get("d"), dayfirst=True, errors="coerce", utc=True)
        if ko is None or pd.isna(ko) or pd.isna(day) or ko <= now or abs((ko.normalize() - day.normalize()).days) > 1:
            continue
        out[pair] = r
    return out


def upcoming_referees(coming):
    return {pair: r["ref"] for pair, r in coming.items() if r.get("ref")}


# ============================================================ odds calibration
def odds_rows_for(ds, tm, k):
    """For every finished match of gameweek k with closing odds, one row per side: our expected goals before the
    deadline, the market's, and the goals scored."""
    rows = []
    for r in ds.fixtures[ds.fixtures["finished"] & (ds.fixtures["event"] == k)].rename(columns={"as": "as_"}).itertuples():
        row = getattr(ds, "results_odds", {}).get(r.id)
        if row and row.get("lh") is not None:
            mh, ma = fixture_lambdas(tm, r.team_h, r.team_a, gw=k)
            rows += [(mh, row["lh"], int(r.hs)), (ma, row["la"], int(r.as_))]
    return rows


def fill_last_season_odds(prev, acc, cache_file=None, first=4):
    """Last season's saved backtest was made without football-data.co.uk, so it has no odds rows. When the site is
    reachable, work them out from the team ratings alone and add them to the saved file. Nothing else in it changes:
    the projections and accuracy figures stay as they were, and an empty list never replaces a filled one."""
    if acc.get("odds_rows") or not getattr(prev, "results_odds", None):
        return acc.get("odds_rows") or []
    rows = []
    for k in range(first, int(prev.fixtures.loc[prev.fixtures["finished"], "event"].max()) + 1):
        rows += odds_rows_for(prev, team_model(at_cutoff(prev, k - 1)), k)
    rows = [[round(m, 4), round(b, 4), g] for m, b, g in rows]
    if not rows:
        return []
    acc["odds_rows"] = rows
    if cache_file and cache_file.exists():
        saved = json.loads(cache_file.read_text())
        saved["odds_rows"] = rows
        tmp = cache_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(saved, separators=(",", ":"), default=str))
        tmp.replace(cache_file)
    print(f"Last season's closing odds added to the saved backtest: {len(rows) // 2} matches")
    return rows


BOOK_START = 0.5      # where the blend stands while the seasons disagree (this season's best fit, December 2026)


def fit_book_weight(rows, last=()):
    """Choose the model/market blend that best predicted actual goals (Poisson log loss). rows: this season's matches,
    last: last season's. The loss is nearly flat in the middle, so the weight only leaves BOOK_START if the new one is
    better in each season, and stays there while this season has too few matches to say (last season alone says 95%)."""
    rows, last = list(rows), list(last)
    both = rows + last
    if len(both) < 40:
        return None
    def loss(w, part):
        tot = 0.0
        for m, k, g in part:
            lam = max(0.05, w * k + (1 - w) * m)
            tot += lam - g * math.log(lam) + math.lgamma(g + 1)
        return tot / len(part)
    grid = [round(x * 0.05, 2) for x in range(21)]
    losses = {w: loss(w, both) for w in grid}
    fitted = best = min(losses, key=losses.get)
    if len(last) >= 40 and len(rows) < 40:
        best = BOOK_START
    elif len(rows) >= 40 and len(last) >= 40 and any(loss(best, p) >= loss(BOOK_START, p) for p in (rows, last)):
        best = BOOK_START
    fit = dict(w=best, n=len(both), model=round(losses[0.0], 4), market=round(losses[1.0], 4), blend=round(losses[best], 4),
               fitted=fitted, matches=len(both) // 2, this=len(rows) // 2, last=len(last) // 2)
    print(f"Bookmaker odds count for {best:.0%} from {fit['matches']} matches ({fit['this']} this season, {fit['last']} last season; "
          f"best fit {fitted:.0%}; error: model {fit['model']}, market {fit['market']}, blend {fit['blend']})")
    return fit


def closing_lambdas(r):
    for H, Dw, A, O, U in (("AvgCH", "AvgCD", "AvgCA", "AvgC>2.5", "AvgC<2.5"), ("B365CH", "B365CD", "B365CA", "B365C>2.5", "B365C<2.5"),
                           ("AvgH", "AvgD", "AvgA", "Avg>2.5", "Avg<2.5")):
        vals = [pd.to_numeric(r.get(c), errors="coerce") for c in (H, Dw, A, O, U)]
        if all(v is not None and not pd.isna(v) and v > 1 for v in vals):
            ph, _, pa = _devig(*vals[:3])
            return implied_goals(ph, pa, _devig(vals[3], vals[4])[0])
    return None


# ============================================================ elite managers
ELITE_N = 500


def import_elite(gw, folder, n=ELITE_N, delay=0.12):
    """Ownership and captaincy among the top n managers in the overall league, once per gameweek (cached)."""
    if gw < 1:
        return None
    path = Path(folder) / f"elite_gw{gw}.json" if folder else None
    if path and path.exists():
        return json.loads(path.read_text())
    try:
        import requests
        s = fpl_session()
        entries = []
        for page in range(1, n // 50 + 1):
            res = s.get(f"{API}/leagues-classic/314/standings/", params={"page_standings": page}, timeout=20).json()
            entries += [r["entry"] for r in res["standings"]["results"]]
            time.sleep(delay)
        own, cap, chips, done = {}, {}, {}, 0
        for e in entries[:n]:
            pk = s.get(f"{API}/entry/{e}/event/{gw}/picks/", timeout=20)
            time.sleep(delay)
            if not pk.ok:
                continue
            pk = pk.json()
            done += 1
            for p in pk.get("picks", []):
                own[p["element"]] = own.get(p["element"], 0) + 1
                if p.get("is_captain"):
                    cap[p["element"]] = cap.get(p["element"], 0) + (2 if pk.get("active_chip") == "3xc" else 1)
            if pk.get("active_chip"):
                chips[pk["active_chip"]] = chips.get(pk["active_chip"], 0) + 1
    except Exception as e:  # noqa: BLE001
        print("Elite sample failed:", e)
        return None
    if not done:
        return None
    out = dict(gw=gw, n=done, own={k: round(v / done, 3) for k, v in own.items()},
               cap={k: round(v / done, 3) for k, v in cap.items()}, chips=chips)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, separators=(",", ":")))
    return out


# ============================================================ set-piece notes
def fetch_set_piece_notes():
    try:
        import requests
        js = fpl_session().get(f"{API}/team/set-piece-notes/", timeout=20).json()
    except Exception as e:  # noqa: BLE001
        print("Set-piece notes not reachable:", e)
        return {}
    return parse_set_piece_notes(js)


def parse_set_piece_notes(js):
    out = {}
    for t in (js.get("teams", []) if isinstance(js, dict) else []):
        notes = [_text(n.get("info_message")).strip() for n in t.get("notes", []) if isinstance(n, dict)]
        notes = [re.sub(r"<[^>]+>", "", n) for n in notes if n]
        if notes and t.get("id") is not None:
            out[int(t["id"])] = notes
    return out


# ============================================================ understat
def fetch_understat(season_start_year):
    """Season xG, xA, xGChain and xGBuildup per player from understat.com (a second opinion).
    Understat now loads its tables through an AJAX endpoint; we ask for it the same way its own pages do."""
    import requests
    url = f"https://understat.com/getLeagueData/EPL/{season_start_year}"
    page = f"https://understat.com/league/EPL/{season_start_year}"
    variants = [
        {"X-Requested-With": "XMLHttpRequest"},
        {"X-Requested-With": "XMLHttpRequest", "Referer": page},
        {"X-Requested-With": "XMLHttpRequest", "Referer": page, "Accept": "application/json, text/javascript, */*; q=0.01",
         "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15"},
    ]
    seen = []
    try:
        with requests.Session() as sess:
            for h in variants:
                if "Referer" in h:
                    sess.get(page, headers={k: v for k, v in h.items() if k == "User-Agent"}, timeout=20)   # pick up any cookies first
                r = sess.get(url, headers=h, timeout=20)
                try:
                    data = r.json()
                except ValueError:
                    data = None
                if isinstance(data, dict) and data.get("players"):
                    return data["players"]
                seen.append(f"HTTP {r.status_code}, {r.headers.get('content-type', '?').split(';')[0]}, starts {r.text.strip()[:30]!r}")
            resp = sess.get(page, timeout=20)
            m = re.search(r"playersData\s*=\s*JSON\.parse\('(.*?)'\)", resp.text)
            if m:
                import codecs
                return json.loads(codecs.decode(m.group(1), "unicode_escape"))
        note_source("Understat (second opinion)", "data endpoint gave " + " | ".join(seen[-1:]) + "; league page had no player table")
    except Exception as e:  # noqa: BLE001
        note_source("Understat (second opinion)", f"{type(e).__name__}: {e}")
    return []


def _ascii(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(s)) if not unicodedata.combining(c)).lower()


def match_understat(rows, players, teams):
    look = team_lookup(teams)
    by_team = {}
    for p in players.itertuples():
        by_team.setdefault(int(p.team), []).append(p)
    out = {}
    for r in rows:
        team_names = str(r.get("team_title", "")).split(",")
        tid = next((look.get(_team_key(n)) for n in reversed(team_names) if look.get(_team_key(n))), None)
        if not tid:
            continue
        name = _ascii(r.get("player_name", ""))
        last = name.split()[-1] if name else ""
        best = None
        for p in by_team.get(tid, []):
            full = _ascii(f"{_text(p.first_name)} {_text(p.second_name)}")
            web = _ascii(_text(p.web_name))
            if name == full or name == web or (last and (last in full.split() or web.endswith(last))):
                best = p
                if name == full:
                    break
        mins = float(r.get("time") or 0)
        if best is not None and mins > 0:
            per = lambda k: round(float(r.get(k) or 0) / mins * 90, 3)
            out[int(best.id)] = dict(mins=int(mins), xg90=per("xG"), npxg90=per("npxG"), xa90=per("xA"),
                                     chain90=per("xGChain"), build90=per("xGBuildup"), goals=int(float(r.get("goals") or 0)))
    return out


# ================================================================ odds
def _team_key(name):
    k = re.sub(r"[^a-z0-9 ]", "", str(name).lower().replace("&", "and")).strip()
    return re.sub(r"\s+", " ", k)


def team_lookup(teams):
    look = {}
    for r in teams.itertuples():
        for n in (r.name, r.short_name):
            look[_team_key(n)] = int(r.id)
    for alias, target in TEAM_ALIASES.items():
        hit = teams.loc[teams["name"] == target, "id"]
        if len(hit):
            look[_team_key(alias)] = int(hit.iloc[0])
    return look


def _pois(lam, k):
    return math.exp(-lam) * lam ** k / math.factorial(k)


def over_chance(mu, line):
    """The fair chance behind an "over" price on any goals line, for a match with mu expected goals. A half line is
    simply the chance of more goals than that. A whole line hands the stake back if the total lands on it, and a
    quarter line is half a bet on each of the two lines either side (2.75 is 2.5 and 3)."""
    parts = [line] if abs(line * 2 - round(line * 2)) < 1e-9 else [line - 0.25, line + 0.25]
    win = refund = 0.0
    for x in parts:
        below = sum(_pois(mu, k) for k in range(math.ceil(x)))         # fewer goals than the line
        same = _pois(mu, int(round(x))) if abs(x - round(x)) < 1e-9 else 0.0
        win += (1 - below - same) / len(parts)
        refund += same / len(parts)
    return win / (1 - refund)


def goals_from_line(p_over, line=2.5):
    """Total expected goals that reproduce an over/under price on this line."""
    lo, hi = 0.2, 7.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if over_chance(mid, line) < p_over else (lo, mid)
    return (lo + hi) / 2


def implied_goals(p_home, p_away, p_over=None, mu=None):
    """Expected goals for each side that reproduce the bookmakers' match prices and either their over/under 2.5 price
    or a total worked out already (mu)."""
    if mu is None:
        mu = goals_from_line(p_over)
    target = p_home - p_away
    lo, hi = 0.03, 0.97
    for _ in range(60):                       # split between the sides from the match odds
        s = (lo + hi) / 2
        lh, la = mu * s, mu * (1 - s)
        ph = [_pois(lh, k) for k in range(12)]
        pa = [_pois(la, k) for k in range(12)]
        diff = sum(ph[i] * pa[j] for i in range(12) for j in range(12) if i > j) - \
            sum(ph[i] * pa[j] for i in range(12) for j in range(12) if i < j)
        lo, hi = (s, hi) if diff < target else (lo, s)
    s = (lo + hi) / 2
    return mu * s, mu * (1 - s)


def _devig(*odds):
    inv = [1 / o for o in odds]
    return [x / sum(inv) for x in inv]


def fd_coming_rows(df):
    """What we keep from football-data.co.uk's fixtures file: per coming match, the date, the referee, and the goals and
    result chances its odds imply (no prices)."""
    df = df.rename(columns=lambda c: str(c).lstrip("\ufeff"))
    if not {"Div", "HomeTeam", "AwayTeam"} <= set(df.columns):
        return []
    out = []
    for r in df[df["Div"].astype(str) == "E0"].to_dict("records"):
        row = dict(d=_text(r.get("Date")), h=_text(r.get("HomeTeam")), a=_text(r.get("AwayTeam")), ref=_text(r.get("Referee")).strip())
        for src, H, Dw, A, O, U in (("Betfair Exchange", "BFEH", "BFED", "BFEA", "BFE>2.5", "BFE<2.5"),
                                    ("bookmaker average", "AvgH", "AvgD", "AvgA", "Avg>2.5", "Avg<2.5")):
            vals = [pd.to_numeric(r.get(c), errors="coerce") for c in (H, Dw, A, O, U)]
            if all(v is not None and not pd.isna(v) and v > 1 for v in vals):
                ph, pd_, pa = _devig(*vals[:3])
                po = _devig(vals[3], vals[4])[0]
                lh, la = implied_goals(ph, pa, po)
                row.update(lh=round(lh, 3), la=round(la, 3), ph=round(ph, 3), pd=round(pd_, 3), pa=round(pa, 3),
                           po=round(po, 3), src=f"football-data.co.uk ({src})")
                break
        out.append(row)
    return out


def odds_from_odds_api(events, look):
    """Bookmaker averages for each match. Any total-goals line counts (2.5, 3, 3.25...): until December 2026 only an
    exact 2.5 did, so the matches expected to have most goals were thrown away. With no total at all, the result odds
    are kept and lh and la stay None; fill_totals() then uses the model's own total."""
    out = {}
    for ev in events:
        h, a = look.get(_team_key(ev.get("home_team"))), look.get(_team_key(ev.get("away_team")))
        if not h or not a:
            continue
        h2h, tot = [], []
        for bk in ev.get("bookmakers", []):
            for m in bk.get("markets", []):
                prices = {o["name"]: o.get("price") for o in m.get("outcomes", []) if o.get("price")}
                if m["key"] == "h2h" and {ev["home_team"], ev["away_team"], "Draw"} <= set(prices):
                    h2h.append(_devig(prices[ev["home_team"]], prices["Draw"], prices[ev["away_team"]]))
                if m["key"] == "totals":
                    lines = {}
                    for x in m.get("outcomes", []):
                        pt = x.get("point")
                        if x.get("price") and isinstance(pt, (int, float)) and 0.5 <= pt <= 8 and abs(pt * 4 - round(pt * 4)) < 1e-9:
                            lines.setdefault(float(pt), {})[x["name"]] = x["price"]
                    tot += [(pt, _devig(pr["Over"], pr["Under"])[0]) for pt, pr in lines.items() if {"Over", "Under"} <= set(pr)]
        if h2h:
            ph, pd_, pa = (float(np.mean([x[i] for x in h2h])) for i in range(3))
            by_line = {}
            for pt, p in tot:
                by_line.setdefault(pt, []).append(p)
            row = dict(lh=None, la=None, ph=round(ph, 3), pd=round(pd_, 3), pa=round(pa, 3), po=None,
                       src=f"The Odds API ({len(h2h)} bookmakers)", n=len(h2h), date=ev.get("commence_time"))
            if by_line:
                mu = sum(len(v) * goals_from_line(float(np.mean(v)), pt) for pt, v in by_line.items()) / len(tot)
                lh, la = implied_goals(ph, pa, mu=mu)
                row.update(lh=round(lh, 3), la=round(la, 3), po=round(over_chance(mu, 2.5), 3))
            print(f"Odds API: {ev.get('home_team')} v {ev.get('away_team')}: "
                  + (f"goals lines {', '.join(f'{pt:g} ({len(v)})' for pt, v in sorted(by_line.items()))}" if by_line
                     else "no goals line, so the total comes from our model"))
            out[(h, a)] = row
    return out


def fill_totals(book, tm):
    """Matches with result odds but no total-goals price: the bookmakers' win and draw chances, our model's total."""
    for (h, a), b in (book or {}).items():
        if b.get("lh") is None:
            mu = sum(fixture_lambdas(tm, h, a))
            lh, la = implied_goals(b["ph"], b["pa"], mu=mu)
            b.update(lh=round(lh, 3), la=round(la, 3), po=round(over_chance(mu, 2.5), 3), src=b["src"] + ", total from our model")


SCORER_MARKET = "player_goal_scorer_anytime"      # The Odds API: soccer player props, US bookmakers, one event per call
SHOT_MAPS = True      # export each player's shots this season (position, xG, outcome) for shot maps
SCORER_DAYS = 2                                   # only fetched this close to the gameweek (about 10 requests a day), to stay inside the 500 free ones a month


def match_scorer_names(prices, cands):
    """Match bookmaker player names to FPL players in the two teams. prices: {name: [implied chances]}.
    cands: [(pid, full_name, web_name)]. Returns {pid: dict(p=mean implied chance, n=bookmakers)}."""
    full = {_ascii(fn): pid for pid, fn, wn in cands if fn}
    web = {}
    last = {}
    for pid, fn, wn in cands:
        web.setdefault(_ascii(wn), []).append(pid)
        if fn:
            last.setdefault(_ascii(fn).split(" ")[-1], []).append(pid)
    out = {}
    for name, ps in prices.items():
        key = _ascii(name).strip()
        pid = full.get(key)
        if pid is None and len(web.get(key, [])) == 1:
            pid = web[key][0]
        if pid is None:
            tail = key.split(" ")[-1] if key else ""
            if len(last.get(tail, [])) == 1:
                pid = last[tail][0]
            elif len(web.get(tail, [])) == 1:
                pid = web[tail][0]
            elif tail and len(tail) >= 4:
                inside = [p for p, fn, wn in cands if fn and tail in _ascii(fn).split(" ")]
                if len(inside) == 1:
                    pid = inside[0]
        if pid is not None and ps:
            out[int(pid)] = dict(p=round(float(min(0.95, max(0.01, np.mean(ps)))), 3), n=len(ps))
    return out


def scorer_prices_from_event(ev):
    """{player name: [implied chance per bookmaker]} from one event-odds reply."""
    prices = {}
    for bk in ev.get("bookmakers", []):
        for m in bk.get("markets", []):
            if m.get("key") != SCORER_MARKET:
                continue
            for o in m.get("outcomes", []):
                if str(o.get("name", "")).lower() == "no" or not o.get("price") or o["price"] <= 1:
                    continue
                name = o.get("description") or o.get("name")
                if name and str(name).lower() != "yes":
                    prices.setdefault(str(name), []).append(1.0 / float(o["price"]))
    return prices


def fetch_scorer_odds(ds, gw, history):
    """Bookmakers' anytime-goalscorer prices for the coming gameweek, for display beside the model's own chance.
    They are NOT used in the projections. Fetched at most once a day, and only close to the gameweek."""
    key = os.environ.get("ODDS_API_KEY")
    label = "Goalscorer prices (comparison only)"
    if not key:
        return {}
    cache = Path(history) / "scorer_odds.json" if history else None
    saved = None
    if cache and cache.exists():
        try:
            saved = json.loads(cache.read_text())
        except Exception:  # noqa: BLE001
            saved = None
    today = dt.date.today().isoformat()
    same_gw = bool(saved and saved.get("gw") == gw)
    from_saved = lambda: {int(k): v for k, v in saved["odds"].items()} if same_gw else {}
    if same_gw and saved.get("day") == today:
        return from_saved()
    fx = ds.fixtures[(ds.fixtures["event"] == gw) & ~ds.fixtures["finished"]]
    if not len(fx):
        return from_saved()
    first = fx["kickoff"].min()
    days = (first - pd.Timestamp.now(tz="UTC")).total_seconds() / 86400 if pd.notna(first) else 99
    if days > SCORER_DAYS:
        return from_saved()
    look = team_lookup(ds.teams)
    pairs = set(zip(fx.team_h.astype(int), fx.team_a.astype(int)))
    pl = ds.players
    names = {int(r.id): (f"{_text(getattr(r, 'first_name', ''))} {_text(getattr(r, 'second_name', ''))}".strip(), _text(r.web_name), int(r.team)) for r in pl.itertuples()}
    out, seen, with_prices = {}, 0, 0
    try:
        import requests
        base = "https://api.the-odds-api.com/v4/sports/soccer_epl/events"
        r = requests.get(base, params=dict(apiKey=key), timeout=20)
        if not r.ok:
            note_source(label, f"The Odds API refused the events list (HTTP {r.status_code}: {r.text[:80]})")
            SOURCE_STATE[label] = bool(from_saved())
            return from_saved()
        for ev in r.json():
            h, a = look.get(_team_key(ev.get("home_team"))), look.get(_team_key(ev.get("away_team")))
            if not h or not a or (int(h), int(a)) not in pairs:
                continue
            seen += 1
            e = requests.get(f"{base}/{ev['id']}/odds", params=dict(apiKey=key, regions="us", markets=SCORER_MARKET, oddsFormat="decimal"), timeout=20)
            if not e.ok:
                continue
            prices = scorer_prices_from_event(e.json())
            if prices:
                with_prices += 1
                cands = [(pid, fn, wn) for pid, (fn, wn, t) in names.items() if t in (int(h), int(a))]
                out.update(match_scorer_names(prices, cands))
    except Exception as e:  # noqa: BLE001
        note_source(label, f"{type(e).__name__}: {e}")
        SOURCE_STATE[label] = bool(from_saved())
        return from_saved()
    if not out:
        note_source(label, f"no goalscorer prices came back ({seen} matches asked, {with_prices} with prices); The Odds API only has these from US bookmakers, and not for every match")
        SOURCE_STATE[label] = bool(from_saved())
        return from_saved()
    SOURCE_STATE[label] = True
    if cache:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(dict(day=today, gw=int(gw), odds=out)))
        except Exception:  # noqa: BLE001
            pass
    print(f"Goalscorer prices: {len(out)} players from {with_prices} of {seen} matches")
    return out


def fetch_odds(teams, upcoming_pairs, saved=None):
    """Bookmaker-implied expected goals for upcoming fixtures: The Odds API if a key is set, and for any match it doesn't
    price, the figures saved from football-data.co.uk (saved: fd_coming's rows, already checked for age and date)."""
    import os
    look = team_lookup(teams)
    odds = {}
    key = os.environ.get("ODDS_API_KEY")
    why = []
    if key:
        try:
            import requests
            r = requests.get(ODDS_API, params=dict(apiKey=key, regions="uk", markets="h2h,totals", oddsFormat="decimal"), timeout=20)
            if r.ok:
                got = odds_from_odds_api(r.json(), look)
                odds.update(got)
                # v6.61: say which events couldn't be used (a team name not recognised, or no result odds)
                for ev in r.json():
                    h_, a_ = look.get(_team_key(ev.get("home_team"))), look.get(_team_key(ev.get("away_team")))
                    if not h_ or not a_:
                        print(f"Odds API: team name not recognised: {ev.get('home_team')} v {ev.get('away_team')}")
                    elif (h_, a_) in upcoming_pairs and (h_, a_) not in got:
                        mk = sorted({m['key'] for bk in ev.get('bookmakers', []) for m in bk.get('markets', [])})
                        print(f"Odds API: {ev.get('home_team')} v {ev.get('away_team')} has no usable prices "
                              f"({len(ev.get('bookmakers', []))} bookmakers, markets {mk or 'none'})")
                print("Odds API requests left this month:", r.headers.get("x-requests-remaining"))
                if not got:
                    why.append(f"The Odds API answered but returned no matches the engine could read ({len(r.json())} events)")
            else:
                why.append(f"The Odds API refused the request (HTTP {r.status_code}: {r.text[:80]})")
        except Exception as e:  # noqa: BLE001
            why.append(f"The Odds API failed ({type(e).__name__})")
    else:
        why.append("no ODDS_API_KEY secret is set")
    missing = set(upcoming_pairs) - {k for k, v in odds.items() if v["lh"] is not None}
    fill = {k: {x: r[x] for x in ("lh", "la", "ph", "pd", "pa", "po", "src")} | {"n": None, "date": r["d"]}
            for k, r in (saved or {}).items() if k in missing and r.get("lh") is not None}
    odds.update(fill)
    if not fill:
        why.append("no recent odds saved from football-data.co.uk for these matches")
    out = {k: v for k, v in odds.items() if k in upcoming_pairs}
    if not out:
        note_source("Bookmaker odds for the next round", "; ".join(why) or "no odds matched the coming fixtures")
    return out


# ================================================================ prices
def price_info(p):
    """FPL's own price-change predictor where the official API provides it, otherwise net transfer pressure.
    Either way, how many managers have bought (tin) and sold (tout) him this gameweek."""
    tin, tout = p.get("transfers_in_event"), p.get("transfers_out_event")
    counts = {} if tin is None or pd.isna(tin) else dict(tin=int(float(tin)), tout=0 if tout is None or pd.isna(tout) else int(float(tout)))
    pctv = p.get("price_change_percent")
    if pctv is not None and not pd.isna(pctv):
        proj = p.get("price_change_projections")
        if isinstance(proj, str):
            try:
                import ast
                proj = ast.literal_eval(proj)
            except (ValueError, SyntaxError):
                proj = None
        steps = [float(x.get("projected_percent", 0)) for x in proj][:3] if isinstance(proj, list) else []
        like = int(proj[0].get("likelihood", 0)) if isinstance(proj, list) and proj else 0
        return dict(src="fpl", pct=round(float(pctv), 1), rate=float(p.get("price_change_hourly_rate") or 0),
                    steps=[round(x, 1) for x in steps], like=like,
                    locked=_text(p.get("price_change_locked_until")) or None, **counts)
    return dict(src="transfers", net=counts["tin"] - counts["tout"], **counts) if counts else None


# ================================================================ rivals
def import_league(league_id, my_id, cur_gw, limit=20):
    """Rivals in a classic mini-league: their squads, captains and chips (public FPL endpoints)."""
    try:
        import requests
        s = fpl_session()
        get = lambda path: s.get(f"{API}/{path}", timeout=20).json()
        standings = get(f"leagues-classic/{league_id}/standings/")
    except Exception as e:  # noqa: BLE001
        print("Could not import league:", e)
        return None
    return league_from_api(standings, my_id, cur_gw, limit,
                           lambda e: get(f"entry/{e}/event/{cur_gw}/picks/"), lambda e: get(f"entry/{e}/history/"))


def league_from_api(standings, my_id, cur_gw, limit, picks_for, history_for):
    rows = standings.get("standings", {}).get("results", [])
    me = next((i for i, r in enumerate(rows) if r["entry"] == my_id), None)
    keep = set(range(min(10, len(rows))))
    if me is not None:
        keep |= set(range(max(0, me - 5), min(len(rows), me + 6)))
    entries = []
    for i in sorted(keep)[:limit + 1]:
        r = rows[i]
        try:
            picks = picks_for(r["entry"])
            hist = history_for(r["entry"])
        except Exception:  # noqa: BLE001
            continue
        pk = picks.get("picks", [])
        entries.append(dict(
            id=r["entry"], team=r.get("entry_name"), manager=r.get("player_name"), rank=r.get("rank"), last_rank=r.get("last_rank"),
            total=r.get("total"), gw_pts=r.get("event_total"), me=r["entry"] == my_id,
            ids=[p["element"] for p in sorted(pk, key=lambda p: p["position"])],
            cap=next((p["element"] for p in pk if p.get("is_captain")), None),
            vice=next((p["element"] for p in pk if p.get("is_vice_captain")), None),
            chip=picks.get("active_chip"), bank=round(picks.get("entry_history", {}).get("bank", 0) / 10, 1),
            chips_used=[dict(name=c["name"], gw=c["event"]) for c in hist.get("chips", [])],
        ))
    return dict(id=standings.get("league", {}).get("id"), name=standings.get("league", {}).get("name"), gw=cur_gw,
                entries=entries)


LEAGUE_PAGE = 50      # FPL returns league standings 50 managers to a page


def import_all_leagues(my_id, cur_gw, first_id=None, max_leagues=None, around=10):
    """Every private or public league the manager is in, classic and head-to-head (FPL lists both on his entry;
    system leagues such as Overall or his country are left out), with the managers closest to him in each: their
    squads, captains and chips. In leagues bigger than one page of standings, the page he's on is fetched, so
    "closest to you" really is. Leagues he has only just joined have no standings until the next gameweek and
    come back marked as new. History requests are shared across leagues."""
    try:
        s = fpl_session()
        get = lambda path, **params: s.get(f"{API}/{path}", params=params or None, timeout=20).json()
        entry = get(f"entry/{my_id}/")
    except Exception as e:  # noqa: BLE001
        print("Could not list leagues:", e)
        return []
    lg_all = entry.get("leagues", {}) or {}
    leagues = [dict(l, kind="classic") for l in lg_all.get("classic", []) if l.get("league_type") != "s"]
    leagues += [dict(l, kind="h2h") for l in lg_all.get("h2h", []) if l.get("league_type") != "s"]
    if first_id:
        leagues.sort(key=lambda l: (str(l.get("id")) != str(first_id), l.get("entry_rank") or 1e9))
    picks_cache, hist_cache, out = {}, {}, []
    def picks_for(e):
        if e not in picks_cache:
            picks_cache[e] = get(f"entry/{e}/event/{cur_gw}/picks/")
        return picks_cache[e]
    def hist_for(e):
        if e not in hist_cache:
            hist_cache[e] = get(f"entry/{e}/history/")
        return hist_cache[e]
    for l in leagues[:max_leagues] if max_leagues else leagues:
        path = f"leagues-{'h2h' if l['kind'] == 'h2h' else 'classic'}/{l['id']}/standings/"
        try:
            first = get(path)
        except Exception:  # noqa: BLE001
            continue
        st = first.get("standings", {}) or {}
        rows = list(st.get("results", []) or [])
        rank = l.get("entry_rank") or 0
        # big league: fetch the page he's on, and keep the top three from page one
        if rank and rank > len(rows) and st.get("has_next"):
            page = (int(rank) - 1) // LEAGUE_PAGE + 1
            try:
                more = (get(path, page_standings=page).get("standings", {}) or {}).get("results", []) or []
                rows = rows[:3] + [r for r in more if r not in rows[:3]]
            except Exception:  # noqa: BLE001
                pass
        if not rows:
            new = (first.get("new_entries", {}) or {}).get("results", []) or []
            out.append(dict(id=l["id"], name=_text(l.get("name")), kind=l["kind"], new=True, size=len(new), my_rank=None,
                            entries=[], gw=cur_gw))
            continue
        me = next((i for i, r in enumerate(rows) if r["entry"] == my_id), None)
        if len(rows) <= 25:
            keep = set(range(len(rows)))
        else:
            keep = set(range(min(3, len(rows))))
            if me is not None:
                keep |= set(range(max(0, me - around), min(len(rows), me + around + 1)))
        sub = dict(first, standings=dict(results=[rows[i] for i in sorted(keep)]))
        lg = league_from_api(sub, my_id, cur_gw, 60, picks_for, hist_for)
        lg.update(size=("50+" if st.get("has_next") else len(rows)), my_rank=rank or None, kind=l["kind"])
        out.append(lg)
    print(f"Leagues: {len(out)} ({sum(1 for x in out if x.get('kind') == 'h2h')} head-to-head, {sum(1 for x in out if x.get('new'))} not started yet)")
    return out


# ================================================================== main
def deadline_times(fixtures, deadlines=None):
    """Each gameweek's deadline: FPL's own when it's known, otherwise 90 minutes before the gameweek's first kick-off."""
    starts = fixtures[fixtures["kickoff"].notna()].groupby("event")["kickoff"].min() - pd.Timedelta(90, unit="min")
    for g, d in (deadlines or {}).items():
        if g in starts.index:
            starts[g] = d
    return starts


def next_gameweeks(fixtures, now, deadlines=None):
    """The first gameweek whose deadline is still ahead, and the ones after it."""
    starts = deadline_times(fixtures, deadlines)
    future = starts[starts > now]
    first = int(future.index.min()) if len(future) else int(fixtures["event"].max())
    return list(range(first, min(39, first + HORIZON)))


def build(ds, with_backtest=True, history=None, team_id=None, league_id=None, odds=True, prev=None, cache=None,
          online=True):
    global BOOK_WEIGHT
    sources = {}
    done = ds.fixtures[ds.fixtures["finished"]]
    now = max(pd.Timestamp.now(tz="UTC"), done["kickoff"].max() + pd.Timedelta(1, unit="min"))
    gws = next_gameweeks(ds.fixtures, now, getattr(ds, "deadlines", None))
    long_gws = list(range(gws[0], 39))
    pending = ds.fixtures[~ds.fixtures["finished"] & (ds.fixtures["event"] < gws[0])]
    up = ds.fixtures[~ds.fixtures["finished"] & ds.fixtures["event"].isin(long_gws)]

    # 1. ClubElo and last season: starting points for teams and players
    elo = fetch_elo(ds.teams) if (online and USE_CLUBELO) else {}
    if USE_CLUBELO:
        sources["ClubElo ratings"] = bool(elo)
    if prev is not None:
        build_priors(ds, prev, elo)
    elif elo:
        mean = np.mean(list(elo.values()))
        ds.team_prior = {t: (math.exp(ELO_K * (e - mean)), math.exp(-ELO_K * (e - mean))) for t, e in elo.items()}
    sources["Last season's data (team and player starting points)"] = prev is not None and bool(ds.player_prior)

    # 2. Referees, cards and closing odds: figures saved from football-data.co.uk (engine/football_data.py)
    store = fd_store()
    ds.results_odds = match_results_file(load_results_file(SEASON, cache, store), ds)
    seasons = [(ds, ds.results_odds)]
    if prev is not None:
        prev.results_odds = match_results_file(load_results_file(PREV_SEASON, cache, store), prev)
        seasons.append((prev, prev.results_odds))
    ref_table, ref_league = referee_table(seasons)
    if not ds.results_odds or not ref_table:
        ref_table, ref_league = saved_referees(store) if store.get("referee_table") else (ref_table, ref_league)
    sources["Referee records (football-data.co.uk)"] = bool(ref_table)
    at = ((store.get("seasons") or {}).get(SEASON) or {}).get("fetched") or (store.get("referee_table") or {}).get("at")
    if at:
        note_source("Referee records (football-data.co.uk)", f"last read {pd.Timestamp(at):%-d %b}; we read this site at most twice a week")

    # 3. Accuracy: this season every run; last season once, then cached
    acc = backtest(ds) if with_backtest else None
    prev_acc = None
    if prev is not None and with_backtest:
        cache_file = Path(history) / f"backtest_{PREV_SEASON}.json" if history else None
        cached = json.loads(cache_file.read_text()) if cache_file and cache_file.exists() else None
        saved_odds = (cached or {}).get("odds_rows") or []
        if cached and cached.get("model", "2026.12-a") != MODEL_VERSION:
            print(f"Last season's backtest cache is for model {cached.get('model', '2026.12-a')}, not {MODEL_VERSION}: "
                  "re-running it (with minutes settings fitted on this season only, so it stays out of sample)")
            cached = None
        if cached:
            prev_acc = cached
        else:
            prev_acc = backtest_last_season(prev, cache)
            prev_acc["odds_rows"] = prev_acc.get("odds_rows") or saved_odds      # an offline run must not lose them
            prev_acc["model"] = MODEL_VERSION
            if cache_file:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(prev_acc, separators=(",", ":"), default=str))
        try:
            fill_last_season_odds(prev, prev_acc, cache_file)
        except Exception as e:  # noqa: BLE001
            print("Last season's closing odds not added:", e)
    lab = lab_tuning([(s, *r) for s, a in ((SEASON, acc), (PREV_SEASON, prev_acc)) for r in (a or {}).get("stack_rows", [])])
    disagree = dict(this=disagreement_record((acc or {}).get("stack_rows", [])), last=disagreement_record((prev_acc or {}).get("stack_rows", [])))
    sources["FPL Lab score tuning"] = bool(lab)
    fit = fit_book_weight([tuple(r) for r in (acc or {}).get("odds_rows", [])], [tuple(r) for r in (prev_acc or {}).get("odds_rows", [])])
    if fit:
        BOOK_WEIGHT = min(0.9, max(0.3, fit["w"]))
        if BOOK_WEIGHT != fit["w"]:
            print(f"Bookmaker weight held at {BOOK_WEIGHT:.0%} (limits: 30% to 90%)")
    sources["Closing odds calibration"] = bool(fit)

    # 4. Odds and referees for the coming fixtures
    kos = {(r.team_h, r.team_a): r.kickoff for r in up.itertuples()}
    book = fetch_odds(ds.teams, set(kos), fd_coming(store, ds.teams, kos, FD_ODDS_DAYS)) if odds and online else {}
    short_of = dict(zip(ds.teams["id"].astype(int), ds.teams["short_name"]))
    g0 = up[up["event"] == gws[0]]
    no_odds = [f"{short_of.get(h)} v {short_of.get(a)}" for h, a in zip(g0.team_h, g0.team_a) if (h, a) not in book] if book else []
    if no_odds:
        print(f"No bookmaker odds for GW{gws[0]}: {', '.join(no_odds)} (model only for these)")
    sources["Bookmaker odds for the next round"] = bool(book)
    gs = fetch_scorer_odds(ds, gws[0], history) if odds and online else {}
    sources.update(SOURCE_STATE)
    up_refs = upcoming_referees(fd_coming(store, ds.teams, kos, FD_REFS_DAYS)) if odds and online else {}
    refs = {}
    for pair, name in up_refs.items():
        rt = ref_table.get(name)
        if rt and ref_league:
            refs[pair] = dict(name=name, league=ref_league["pens"], **rt)
        elif ref_league:
            refs[pair] = dict(name=name, league=ref_league["pens"], pens=ref_league["pens"], yel=ref_league["yel"],
                              red=ref_league["red"], fouls=ref_league["fouls"], n=0, raw_pens=0)
    sources["Referee appointments for the next round"] = bool(refs)
    if not refs:
        note_source("Referee appointments for the next round", "not in our latest copy of football-data.co.uk's list, which we read at most twice a week")

    # 5. Elite managers, set-piece notes, Understat
    live_ok = getattr(ds, "live_ok", False)
    elite = import_elite(gws[0] - 1, history) if online and live_ok else None
    sources["Top 500 managers' teams"] = bool(elite)
    sp_notes = fetch_set_piece_notes() if online and live_ok else {}
    sources["FPL set-piece notes"] = bool(sp_notes)
    us = match_understat(fetch_understat(int(SEASON[:4])), ds.players, ds.teams) if (online and USE_UNDERSTAT) else {}
    if USE_UNDERSTAT:
        sources["Understat (second opinion)"] = bool(us)
    sources["Match data up to date with the official game"] = not getattr(ds, "behind", 0)

    hand, hand_off = hand_checks(ds, gws, now=now)         # the owner's Minutes check: never in the backtests above
    # first the coming gameweek without the answers, for everyone (a penalty taker's answer moves his team-mates too)
    alone = {int(it["p"]["id"]): it for it in fit_and_project(ds, gws, detail=True, book=book, refs=refs)[-1]} if hand else {}
    hand = hand_blend(hand, alone)                         # an answer counts halfway between what it says and our own chance
    tm, prof, league, rates, rot, proj = fit_and_project(ds, long_gws, detail=True, simulate=True, book=book, refs=refs, hand=hand)
    # the same projections with each team's home and away splits switched on, for the app's venue view
    global VENUE_IN_MODEL
    VENUE_IN_MODEL = True
    try:
        proj_v = project(ds, tm, rates, prof, gws, keep_detail=False, rot=rot, simulate_gws=False, hand=hand)
        ep_venue = {int(it["p"]["id"]): it["ep"][:HORIZON] for it in proj_v}
        venue_lams = {(r.team_h, r.team_a): blended_lambdas(tm, r.team_h, r.team_a, gw=r.event)
                      for r in ds.fixtures[~ds.fixtures["finished"]].itertuples()}
    finally:
        VENUE_IN_MODEL = False
    surprise, calls = trend_signals(ds, tm)
    ttab = team_table(ds, tm)
    pct = percentiles(rates, ["npxg90", "xa90", "box90", "shots90", "dc90", "aerial90", "share_g"])
    form = player_form(ds)
    extras = team_extras(ds, tm)
    tm["prof"] = prof
    team_ctx, player_ctx = narratives(ds, tm, ttab, rates)
    tm["ctx"] = team_ctx
    team_sum, player_sum = plain_summaries(ds, tm, ttab, rates, gws, {int(it["p"]["id"]): it for it in proj})

    att = np.array([tm["att"][t] for t in tm["ids"]])
    dfn = np.array([tm["dfn"][t] for t in tm["ids"]])
    teams = {}
    for i, t in enumerate(tm["ids"]):
        row = ds.teams.loc[ds.teams["id"] == t].iloc[0]
        teams[t] = dict(
            id=int(t), code=code_number(row.get("code")), name=row["name"], short=row["short_name"],
            att=round(tm["att"][t], 3), dfn=round(tm["dfn"][t], 3), gen=round(tm["gen"][t], 3),
            att_score=round(100 * (att[i] - att.min()) / ((att.max() - att.min()) or 1)),
            def_score=round(100 * (dfn.max() - dfn[i]) / ((dfn.max() - dfn.min()) or 1)),
            **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in ttab[t].items()},
            prof={side: {c: [round(v["pm"], 3), round(v["idx"], 2), v["most"]] for c, v in prof.get(t, {}).get(side, {}).items()}
                  for side in ("def", "att")},
            **extras.get(t, {}),
            elo=round(elo[t]) if t in elo else None,
            notes=sp_notes.get(int(t), []),
            ctx=team_ctx.get(t), summary=team_sum.get(t), surprise=surprise.get(int(t)),
            pen=round(tm.get("pen", {}).get(t, 0.0), 3),
            rform={k_: (round(v_, 3) if isinstance(v_, float) else v_) for k_, v_ in tm.get("form", {}).get(t, {}).items()},
        )
    cong = {}
    for (team, g, opp), c in rot["fixture"].items():
        cong.setdefault(int(team), {})[int(g)] = dict(comp=c["comp"], ko=c["ko"], days=c["days"], before=c["before"])
    for t, c in cong.items():
        teams[t]["cong"] = c

    players = []
    for it in proj:
        p, r = it["p"], it["r"]
        nx = it["next"]
        own = float(p.get("selected_by_percent") or 0)
        why = explain(it, teams, ttab, prof, pct, tm) if nx and (it["ep"][0] >= 1.5 or own >= 2) else []
        s = r["season"] or {}
        pid = int(p["id"])
        sim0 = sim_summary(it["sims"][0]) if it["sims"] and nx and (it["hand"]["m"] if it["hand"] else r["emins"]) >= 20 else None
        haul_all = [round(float((x >= 10).mean()), 3) if x is not None and x.any() else 0.0 for x in it["sims"]]
        haul_by_gw = haul_all[:HORIZON]
        ep_long = it["ep"]
        it["ep"] = it["ep"][:HORIZON]
        rp = rot["player"].get(pid, {})
        players.append(dict(
            id=pid, code=code_number(p.get("player_code")), n=_text(p.get("web_name")), fn=f"{_text(p.get('first_name'))} {_text(p.get('second_name'))}".strip(),
            t=int(p["team"]), pos=r["pos"], price=round(float(p.get("now_cost") or 0), 1), own=round(own, 1),
            st=_text(p.get("status")) or "a", news=_text(p.get("news")), gs=gs.get(pid),
            cards=it.get("cards") if it.get("cards") and it["cards"]["y"] >= it["cards"]["need"] - 2 else None,
            pen=int(p["penalties_order"]) if p.get("penalties_order") is not None and not pd.isna(p.get("penalties_order")) else None,
            ep=it["ep"], ep6=round(sum(it["ep"]), 1), av=[round(a, 2) for a in it["av"]], fc=fpl_chance(p),
            fpl_ep=float(p["ep_next"]) if p.get("ep_next") is not None and not pd.isna(p.get("ep_next")) else None,
            mins=round(r["emins"]), p60=round(r["p60"], 2), p1=round(r["p1"], 2), share_g=round(r["share_g"], 3), share_a=round(r["share_a"], 3),
            dc_hit=round(r["dc_hit"], 2), bonus90=round(r["bonus90"], 2),
            season={k: (round(v, 2) if isinstance(v, float) else v) for k, v in s.items()},
            prof={c: round(v, 3) for c, v in r["profile"].items()} if r["profile"] and r["np_xg"] >= 0.3 else None,
            pct={k: v["p"] for k, v in pct.get(pid, {}).items() if v["ranked"]},
            next=dict(xg=round(nx["xg"], 3), xa=round(nx["xa"], 3), cs=round(nx["cs"], 3), dc_p=round(nx["dc_p"], 3),
                      dc_proj=round(nx["dc_proj"], 1), ret=round(nx["ret"], 3), style=round(nx["style"], 3),
                      opp=int(nx["opp"]), home=bool(nx["home"]), lf=round(nx["lf"], 2), la=round(nx["la"], 2),
                      rot=round(nx["rot_factor"], 2), rested=bool(nx.get("rested")), breakdown=nx["breakdown"]) if nx else None,
            sim=sim0, haul=haul_by_gw,
            ep_long=ep_long if r["emins"] >= 20 else None,
            haul_long=haul_all if tc_candidate(r) else None,
            pc=price_info(p),
            el=dict(own=elite["own"].get(str(int(p["id"])), elite["own"].get(int(p["id"]), 0)),
                    cap=elite["cap"].get(str(int(p["id"])), elite["cap"].get(int(p["id"]), 0))) if elite else None,
            us=us.get(int(p["id"])),
            prior=bool(ds.player_prior.get(int(p["id"]))),
            form=form.get(pid, []) if s.get("mins", 0) >= 90 else [],
            rot=dict(n_c=rp.get("n_c", 0), s_c=rp.get("s_c", 0), n_n=rp.get("n_n", 0), s_n=rp.get("s_n", 0),
                     last_cup=rp.get("last_cup")) if rp.get("n_c") or rp.get("last_cup") else None,
            epf=it.get("epf") if r["emins"] >= 1 or (r.get("season") or {}).get("mins") else None,
            bd6=it.get("comp6"), taker=bool(r.get("taker")),
            epv=[round(x, 2) for x in ep_venue.get(pid, [])] or None,
            ctx=player_ctx.get(pid), summary=player_sum.get(pid),
            why=why,
        ))
        if it["hand"]:
            players[-1]["hand"] = {**it["hand"], "model": hand_model(alone[pid])}
    if SHOT_MAPS and len(ds.shots) and "x" in ds.shots:
        code = {"goal": "g", "save": "s", "post": "m", "miss": "m", "block": "b", "blocked-off-line": "b"}
        shp = {}
        for r in ds.shots.itertuples():
            if pd.isna(r.player) or pd.isna(r.x) or pd.isna(r.y):
                continue
            shp.setdefault(int(r.player), []).append([round(float(r.x), 1), round(float(r.y), 1), round(float(r.xg), 2),
                                                      code.get(str(r.outcome), "m"), int(r.opp) if pd.notna(r.opp) else 0, int(bool(r.pen))])
        for x in players:
            if x["id"] in shp:
                x["shots"] = shp[x["id"]]
    w_fpl, kappa = (lab["w_fpl"], lab["kappa"]) if lab else (0.0, 1.0)
    recent = ds.hist[ds.hist["event"] > tm["last_gw"] - 3].groupby(["element", "event"])["event_points"].sum()
    hauled = {int(e) for (e, _), v in recent.items() if v >= 10}
    hand_moved = {}     # team-mates of the players checked by hand whose points moved with them: {id: points without the answers}
    for x in players:   # FPL Lab points and captain score for the coming gameweek
        model0 = x["ep"][0]
        x["model_ep"] = model0
        was0 = alone[x["id"]]["ep"][0] if x["id"] in alone else model0      # without any minutes checked by hand
        # FPL's figure leans on recent points, so straight after a haul it overrates players (tested: it projected 5.8
        # for players with a 10+ score in their last three, who went on to average 3.6; our model said 3.8)
        wf = 0.0 if x["id"] in hauled else w_fpl
        x["hot_fpl_off"] = x["id"] in hauled and x["fpl_ep"] is not None and w_fpl > 0
        x["lab"] = round((1 - wf) * model0 + wf * x["fpl_ep"], 2) if x["fpl_ep"] is not None else model0
        if abs(was0 - model0) > 0.004 or x.get("hand"):
            auto = round((1 - wf) * was0 + wf * x["fpl_ep"], 2) if x["fpl_ep"] is not None else was0
            if x.get("hand"):
                x["hand"]["model"]["ep"] = auto
            else:
                hand_moved[x["id"]] = auto
        x["ep"][0] = x["lab"]
        x["ep6"] = round(sum(x["ep"]), 1)
        if x["ep_long"]:
            x["ep_long"][0] = x["lab"]
        xgi = (x["next"]["xg"] + x["next"]["xa"]) if x["next"] else 0.0
        x["cap"] = round(x["lab"] + kappa * xgi, 2)
    for x in players:   # keep the file light: players who never feature carry only the basics
        if x["mins"] < 1 and not (x["season"] or {}).get("mins") and not x.get("hand"):
            x.update(season={}, next=None, rot=None, haul=[], pct={}, why=[], form=[], sim=None)
        elif x["rot"] and not x["rot"]["n_c"]:
            x["rot"] = None
    players.sort(key=lambda x: -x["ep6"])
    fpl_gap = fpl_gap_check(players)

    pend_ids = set(pending["id"])
    fixtures = []
    for r in ds.fixtures[ds.fixtures["event"].isin(long_gws) & ~ds.fixtures["finished"]].sort_values("kickoff").itertuples():
        if r.id in pend_ids:
            continue
        lh, la = blended_lambdas(tm, r.team_h, r.team_a, gw=r.event)
        mh, ma = fixture_lambdas(tm, r.team_h, r.team_a, gw=r.event)
        b = book.get((r.team_h, r.team_a))
        vl = venue_lams.get((r.team_h, r.team_a), (lh, la))
        fixtures.append(dict(gw=int(r.event), h=int(r.team_h), a=int(r.team_a), lh=round(lh, 2), la=round(la, 2),
                             lhv=round(vl[0], 2), lav=round(vl[1], 2),
                             mh=round(mh, 2), ma=round(ma, 2), book=b, ref=refs.get((r.team_h, r.team_a)),
                             ko=r.kickoff.isoformat() if pd.notna(r.kickoff) else None))
    special = []
    counts = {}
    for f in fixtures:
        for t in (f["h"], f["a"]):
            counts[(t, f["gw"])] = counts.get((t, f["gw"]), 0) + 1
    for g in long_gws:
        doubles = [int(t) for t in tm["ids"] if counts.get((t, g), 0) >= 2]
        blanks = [int(t) for t in tm["ids"] if counts.get((t, g), 0) == 0]
        if doubles or blanks:
            special.append(dict(gw=g, doubles=doubles, blanks=blanks))
    first_ko = min((f["ko"] for f in fixtures if f["gw"] == gws[0] and f["ko"]), default=None)

    prev_weeks = []
    if prev_acc:
        more = last_season_scores(prev, prev_acc)
        prev_weeks = [{"gw": w.get("gw"), "mae": w.get("mae"), "mae_fpl": w.get("mae_fpl"), **more.get(w.get("gw"), {})} for w in prev_acc.get("weeks", [])]

    data = dict(
        meta=dict(generated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), source=ds.source, season=SEASON,
                  hand=dict(n=len(hand), off=hand_off, moved=hand_moved, record=hand_record(history, ds)),
                  model_version=MODEL_VERSION, proxy=(os.environ.get("FPL_PROXY_URL") or "").rstrip("/") or None, push=push_address(), beacon=(os.environ.get("CF_BEACON_TOKEN") or "").strip() or None, commit=(os.environ.get("GITHUB_SHA") or "")[:7] or None,
                  last_gw=tm["last_gw"], gws=gws, first_kickoff=first_ko,
                  deadlines=[dict(gw=int(g), at=d.isoformat()) for g, d in deadline_times(ds.fixtures, getattr(ds, "deadlines", None)).items() if g in gws], matches=int(len(tm["m"])),
                  pending=[dict(h=int(r.team_h), a=int(r.team_a), gw=int(r.event),
                                ko=r.kickoff.isoformat() if pd.notna(r.kickoff) else None) for r in pending.itertuples()],
                  mu_h=round(tm["mu_h"], 3), mu_a=round(tm["mu_a"], 3), sims=SIM_N, start_games=TEAM_START_MATCHES if USE_TEAM_START else TEAM_PRIOR_MATCHES,
                  cats={c: CAT_SHORT[c] for c in CATS}, league={c: round(v, 3) for c, v in league.items()},
                  rules=dict(ft_max=5, hit=4, chip_half_end=19, squad_max_per_club=3),
                  horizon=HORIZON, long_gws=long_gws, special=special,
                  unscheduled=getattr(ds, "unscheduled", []),
                  source_notes=SOURCE_NOTES, disagree=disagree, fpl_gap=fpl_gap, no_odds=no_odds, minutes_capped=tm.get("minutes_capped", {}), avail_decay=AVAIL_DECAY if USE_AVAIL_DECAY else None, haul_test=HAUL_TEST, later=LATER_SHARE, average=dict(add=AVG_ADD, real=getattr(ds, "fpl_average", {}), weeks=average_record(history, getattr(ds, "fpl_average", {}))), sim_test=SIM_TEST, venue=VENUE_TEST, form_test=FORM_TEST, future_test=FUTURE_TEST, breakout_test=BREAKOUT_TEST, trend_calls=calls, home_adv=round(tm["mu_h"] / tm["mu_a"] - 1, 3),
                  odds=dict(n=len(book), src=sorted({v["src"] for v in book.values()}), weight=BOOK_WEIGHT, fit=fit),
                  data_check=data_checks(ds, gws),
                  refs=dict(league=ref_league, n=len(ref_table)), sources=sources, lab=lab,
                  elite=dict(gw=elite["gw"], n=elite["n"], chips=elite["chips"]) if elite else None),
        teams=list(teams.values()), fixtures=fixtures, players=players,
        accuracy={k: v for k, v in acc.items() if k not in ("odds_rows", "stack_rows")} if acc else None,
        accuracy_prev=dict(calibration=prev_acc.get("calibration"), summary={**(prev_acc.get("summary") or {}), **extra_summary(prev_weeks)},
                           # v6.55: one row per gameweek (error only) for the accuracy page's strips
                           weeks=prev_weeks)
                      if prev_acc else None,
        referees=[dict(name=k, **v) for k, v in sorted(ref_table.items(), key=lambda kv: -kv[1]["pens"])],
        live=live_record(history, ds),
        my=import_team(team_id, gws[0]) if team_id else None,
        matches=safe_matches(ds),                       # main() saves it as its own file
        season_hist=season_history(ds, (acc or {}).get("stack_rows", [])),
        calendar=calendar_export(ds, now),
    )
    if data["my"] and data["my"].get("raw"):
        data["my"]["sell"] = selling_prices(data["my"]["raw"], ds, data["my"]["ids"])
        raw_ = data["my"].pop("raw")
        data["my"]["audit"] = season_audit(raw_, ds)
        try:
            data["my"]["luck"] = decisions_vs_luck(raw_, ds, (acc or {}).get("stack_rows", []))
        except Exception as e:  # noqa: BLE001
            print("Decisions vs luck skipped:", e)
    # Leagues and rivals are no longer fetched here: each visitor's device loads its own (v6.49). import_all_leagues
    # and import_league stay as the reference the app's JavaScript port follows (loadLeagues in site/index.html).
    return data


def code_number(x):
    """A club's or player's number on the Premier League's site (for badges and photos), or None if we don't have it."""
    x = pd.to_numeric(x, errors="coerce")
    return int(x) if pd.notna(x) and x > 0 else None


def run_changes(folder, data):
    """What moved since the previous run: projections, injury news, prices and fixtures. Saves this run for next time."""
    if not folder:
        return None
    path = Path(folder) / "last_run.json"
    snap = dict(generated=data["meta"]["generated"], gw=data["meta"]["gws"][0],
                special=[x["gw"] for x in data["meta"].get("special", [])],
                players={p["id"]: [p["ep"][0] if p["ep"] else 0, p["ep6"], p["st"], p["news"], p["price"]] for p in data["players"]})
    old = json.loads(path.read_text()) if path.exists() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap, separators=(",", ":")))
    if not old:
        return None
    rows = []
    for p in data["players"]:
        o = old["players"].get(str(p["id"]))
        if not o:
            continue
        e0, e6, st, news, price = o
        if p["news"] != news and (p["news"] or news):
            rows.append(dict(id=p["id"], kind="news", text=p["news"] or "Injury flag removed", w=3 + p["ep6"] / 10))
        if round(p["price"] - price, 1):
            rows.append(dict(id=p["id"], kind="price", text=f"Price {'up' if p['price'] > price else 'down'} to £{p['price']:.1f}m",
                             w=1 + p["own"] / 20))
        if abs(p["ep6"] - e6) >= 3 and max(p["ep6"], e6) >= 15:
            rows.append(dict(id=p["id"], kind="proj", text=f"Next six gameweeks {e6:.1f} → {p['ep6']:.1f}", w=abs(p["ep6"] - e6) / 2,
                             up=p["ep6"] > e6))
    new_special = [g for g in snap["special"] if g not in old.get("special", [])]
    rows.sort(key=lambda r: -r["w"])
    return dict(since=old["generated"], new_gw=snap["gw"] != old["gw"], special=new_special, rows=rows[:25])


def deadline_reminder(data, folder, topic, url=None, now=None):
    """A phone notification about a day before the deadline (via ntfy.sh): captain, squad warnings and price falls.
    Sent once per gameweek; the gameweeks already notified are kept in site/history/notified.json."""
    if not topic or not data.get("my"):
        return None
    ko = data["meta"].get("first_kickoff")
    if not ko:
        return None
    gw = data["meta"]["gws"][0]
    dl = pd.Timestamp(ko).tz_convert("UTC") - pd.Timedelta(90, unit="min")
    now = now or pd.Timestamp.now(tz="UTC")
    hours = (dl - now).total_seconds() / 3600
    path = Path(folder) / "notified.json"
    sent = json.loads(path.read_text()) if path.exists() else []
    if gw in sent or not (10 <= hours <= 34):
        return None
    P = {p["id"]: p for p in data["players"]}
    squad = [P[i] for i in data["my"]["ids"] if i in P]
    fit = [p for p in squad if p["st"] == "a"]
    caps = sorted(fit, key=lambda p: -(p.get("cap") if p.get("cap") is not None else p["ep"][0]))
    lines = []
    if caps:
        lines.append(f"Captain: {caps[0]['n']}" + (f" (vice {caps[1]['n']})" if len(caps) > 1 else ""))
    warn = [f"{p['n']} {('injured' if p['st'] == 'i' else 'suspended' if p['st'] == 's' else 'doubtful')}" for p in squad if p["st"] in ("i", "s") or (p["st"] == "d" and not p.get("hand"))]
    warn += [f"{p['n']} {dict(half='50–50 to start', bench='not expected to start', out='not expected to play')[p['hand']['a']]}"
             for p in squad if p.get("hand") and p["hand"]["a"] != "start" and p["st"] not in ("i", "s")]      # minutes checked by hand
    warn += [f"{p['n']} rotation risk" for p in squad if p.get("next") and p["next"].get("rot", 1) < 0.9 and not p.get("hand")]
    falls = [p["n"] for p in squad if (p.get("pc") or {}).get("src") == "fpl" and ((p["pc"].get("steps") or [0])[0] <= -100)]
    if warn:
        lines.append("Watch: " + ", ".join(warn[:4]))
    if falls:
        lines.append("Price falls tonight: " + ", ".join(falls[:4]))
    if len(lines) == 1:
        lines.append("No injuries or price falls in your squad.")
    body = "\n".join(lines)
    title = f"FPL Lab: GW{gw} deadline {dl.tz_convert('Europe/London').strftime('%a %H:%M')}"
    try:
        import requests
        headers = {"Title": title, "Tags": "soccer"}
        if url:
            headers["Click"] = url
        requests.post(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), headers=headers, timeout=15)
    except Exception as e:  # noqa: BLE001
        print("Reminder not sent:", e)
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(set(sent + [gw]))))
    print("Deadline reminder sent:", title)
    return body


def json_safe(o):
    """Replace NaN and infinity with null: browsers reject them in JSON, which stops the whole app loading."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [json_safe(v) for v in o]
    if isinstance(o, np.generic):
        return json_safe(o.item())
    return o


FPL_GAP = 2.5    # points: a projection this far from FPL's own figure gets a warning (v6.61)


def fpl_gap_check(players):
    """Players whose projection for the coming gameweek is more than FPL_GAP points from FPL's own figure (either
    of them 2+). Adds a sentence to the player's "In plain terms" text, prints a log line and returns the list for
    meta.fpl_gap. FPL's figure (ep_next) is his form, points a match over 30 days, times his chance of playing; it
    ignores the opponent (last season it also moved a little with the fixture). So a gap isn't proof either way: it's a
    prompt to check the news and the minutes."""
    out = []
    for p in players:
        ours, fpl = (p.get("ep") or [None])[0], p.get("fpl_ep")
        if ours is None or fpl is None or max(ours, fpl) < 2 or abs(ours - fpl) <= FPL_GAP:
            continue
        gap = round(ours - fpl, 1)
        out.append(dict(id=p["id"], n=p["n"], ours=round(ours, 1), fpl=round(fpl, 1), gap=gap))
        if p.get("st") in ("i", "s", "u", "n") or p.get("hand"):
            continue            # his minutes have just been checked, or he's out: the summary already starts with why, and FPL's figure is just catching up
        line = (f"Big gap with FPL: we have {ours:.1f} this week, FPL has {fpl:.1f}. FPL’s figure is his average points over the last 30 days times "
                "his chance of playing; ours is built from his chances, minutes and the fixture. "
                + ("Worth checking his news and whether he’s starting." if gap > 0 else
                   "FPL’s figure tends to run high after a big score (tested: see How accurate)."))
        p["summary"] = ((p.get("summary") or "") + " " + line).strip()
    out.sort(key=lambda x: -abs(x["gap"]))
    if out:
        print(f"FPL gap check: {len(out)} players more than {FPL_GAP} points from FPL’s figure:",
              ", ".join(f"{x['n']} {x['ours']} v {x['fpl']}" for x in out[:12]))
    return out


STATS_GRACE_H = 36       # hours after kick-off before a match without player stats counts as a fault, not a delay
MIN_CLUB_PLAYERS = 9     # a club always uses 11 or more; fewer rows than this means its stats are missing


def data_checks(ds, gws, now=None):
    """Is the match data complete? Catches a gameweek, a stats file or a shots file that went missing on the way in.
    Returns (passed, failed) lines for sanity_checks. A postponed match is fine: FPL lists it without a gameweek, or
    in its new one. A match that has only just finished gets STATS_GRACE_H hours for its stats to arrive."""
    ok, bad = [], []
    fx = ds.fixtures
    now = pd.Timestamp.now(tz="UTC") if now is None else now
    n_teams = len(ds.teams)
    total, off = n_teams * (n_teams - 1), len(getattr(ds, "unscheduled", []) or [])
    live = getattr(ds, "fixtures_live", False)
    short = total - len(fx) - off
    done = fx[fx["finished"]]
    last = int(done["event"].max()) if len(done) else 0
    per = fx.groupby("event").size()
    # without FPL's own list we can't tell a postponed match from a missing one, so allow a few
    if short > (0 if live else 3):
        thin = [f"GW{g} has {int(per.get(g, 0))}" for g in range(1, 39) if per.get(g, 0) < n_teams // 2]
        bad.append(f"{len(fx)} of {total - off} matches loaded ({', '.join(thin[:6]) or 'no gameweek looks short'}): a gameweek’s file is missing")
    elif short < 0:
        bad.append(f"{len(fx)} matches loaded, more than the {total - off} there should be")
    else:
        moved = [f"GW{g} ({int(per.get(g, 0))})" for g in range(1, last + 1) if per.get(g, 0) != n_teams // 2]
        ok.append(f"all {len(fx)} matches loaded" + (f", {off} without a date yet" if off else "") + (f", {short} unaccounted for" if short > 0 else "")
                  + (f"; gameweeks without {n_teams // 2} matches: {', '.join(moved)}" if moved else ""))
    names = dict(zip(ds.teams["id"], ds.teams["short_name"]))
    due = done[done["kickoff"].isna() | (done["kickoff"] < now - pd.Timedelta(STATS_GRACE_H, unit="h"))]
    h = ds.hist[ds.hist["minutes"] > 0] if len(ds.hist) else ds.hist
    have = h.groupby(["event", "team"])["element"].nunique().to_dict() if len(h) else {}
    missing = {}
    for r in due.itertuples():
        for t in (r.team_h, r.team_a):
            if have.get((r.event, t), 0) < MIN_CLUB_PLAYERS:
                missing.setdefault(int(r.event), set()).add(names.get(t, "?"))
    if missing:
        bad.append("player stats missing for " + "; ".join(
            f"GW{g}: {', '.join(sorted(v)) if len(v) <= 4 else str(len(v)) + ' clubs'}" for g, v in sorted(missing.items())))
    else:
        ok.append(f"player stats in for every club in all {due['event'].nunique()} finished gameweeks")
    with_shots = set(ds.shots["fixture"]) if len(ds.shots) else set()
    no_shots = due[~due["id"].isin(with_shots)]
    hd = h[h["fixture"].isin(set(due["id"]))] if len(h) else h      # only matches past the grace period: later ones may still be filling in
    detail = hd.groupby("event")["touches"].apply(lambda s: s.notna().mean()).to_dict() if len(hd) and "touches" in hd else {}
    no_detail = [g for g in sorted(due["event"].unique()) if detail.get(g, 0.0) < 0.5]
    if len(no_shots) >= 3 or no_detail:
        bad.append("match detail missing: " + "; ".join(
            ([f"no shots for {len(no_shots)} matches (GW{', GW'.join(str(g) for g in sorted(no_shots['event'].unique()))})"] if len(no_shots) >= 3 else [])
            + ([f"no player match stats for GW{', GW'.join(str(g) for g in no_detail)}"] if no_detail else [])))
    else:
        ok.append("shots and player match stats in for every finished gameweek" + (f" (no shots for {len(no_shots)} match{'es' if len(no_shots) > 1 else ''})" if len(no_shots) else ""))
    # the source can stop updating altogether: those matches are left out (nobody is counted as having missed them), so publish, but say so
    late = fx[~fx["finished"] & fx["kickoff"].notna() & (fx["kickoff"] < now - pd.Timedelta(STATS_GRACE_H, unit="h"))]
    if len(late):
        gl = ", ".join(f"GW{int(g)}" for g in sorted(late["event"].unique()))
        ok.append(f"WARNING: no results yet for {len(late)} match{'es' if len(late) > 1 else ''} already played ({gl}): the match data is behind, so projections leave them out")
        print(f"::warning::No results yet for {len(late)} matches already played ({gl}): the match data is behind")
    nxt = getattr(ds, "fpl_next", None)
    if nxt and gws:
        dls = getattr(ds, "deadlines", {}) or {}
        near = any(abs((now - dls[g]).total_seconds()) < 3 * 3600 for g in (nxt, nxt - 1, gws[0]) if g in dls)   # FPL switches over a little after each deadline
        if gws[0] == nxt or (near and abs(gws[0] - nxt) == 1):
            ok.append(f"coming gameweek (GW{gws[0]}) agrees with FPL")
        else:
            bad.append(f"we think GW{gws[0]} is next, FPL says GW{nxt}")
    return ok, bad


SHIFT_WARN = 0.25        # points: average change in next-gameweek projections that's worth a look


def projection_shift(folder, data):
    """How far projections moved since the last run for the same gameweek: the average change for players we had on
    2+ points. A warning only: 3 of 59 real runs moved by 0.33 for good reasons."""
    path = Path(folder) / "last_run.json" if folder else None
    if not path or not path.exists():
        return None
    try:
        old = json.loads(path.read_text())
        if old.get("gw") != data["meta"]["gws"][0]:
            return None
        ch = [abs((p["ep"][0] or 0) - old["players"][str(p["id"])][0]) for p in data["players"]
              if p.get("ep") and str(p["id"]) in old["players"] and (old["players"][str(p["id"])][0] or 0) >= 2]
    except Exception as e:  # noqa: BLE001
        print("Projection shift not measured:", e)
        return None
    if len(ch) < 50:
        return None
    s = round(float(np.mean(ch)), 3)
    print(f"Projections moved {s} points on average since the last run" + (" - WARNING: more than usual, worth a look" if s > SHIFT_WARN else ""))
    return s


def sanity_checks(data):
    """Checks a run must pass before it replaces the live data. Returns (passed, failed) lists of plain-English lines."""
    ok, bad = (list(x) for x in data["meta"].get("data_check") or ([], []))
    shift = data["meta"].get("shift")
    if shift is not None:
        ok.append(f"projections moved {shift:.2f} points on average since the last run" + (" (more than usual)" if shift > SHIFT_WARN else ""))
    def check(cond, good, fail):
        (ok if cond else bad).append(good if cond else fail)
    ps = data.get("players", [])
    check(len(ps) >= 400, f"{len(ps)} players loaded", f"only {len(ps)} players loaded (expected 400+)")
    gw0 = data["meta"]["gws"][0] if data["meta"].get("gws") else None
    fx = [f for f in data.get("fixtures", []) if f.get("gw") == gw0]
    check(len(fx) >= 6, f"{len(fx)} fixtures in GW{gw0}", f"only {len(fx)} fixtures found for GW{gw0}")
    regular = [p for p in ps if p.get("st") == "a" and (p.get("season") or {}).get("mins", 0) >= 270]
    live = [p for p in regular if p.get("ep") and (p["ep"][0] or 0) >= 1.0]
    share = len(live) / max(1, len(regular))
    check(share >= 0.6, f"{share:.0%} of regular players have a sensible projection",
          f"only {share:.0%} of regular players have a projection of 1+ point (expected most)")
    bad_num = sum(1 for p in ps for x in (p.get("ep") or []) if x is None or x != x or x < 0 or x > 30)
    check(bad_num == 0, "no impossible projections", f"{bad_num} impossible projections (blank, negative or over 30)")
    mc = data["meta"].get("minutes_capped") or {}
    ok.append("expected minutes come from the minutes model (no team cap)" if not TEAM_MINUTES_CAP else
              "every team’s expected minutes fit within 990" if not mc else
              f"{len(mc)} team{'s' if len(mc) != 1 else ''}’ expected minutes scaled down to fit 990")
    gap = data["meta"].get("fpl_gap") or []
    ok.append(f"{len(gap)} player{'s' if len(gap) != 1 else ''} more than {FPL_GAP} points from FPL’s own figure"
              + (f" (biggest: {', '.join(x['n'] + ' ' + str(x['ours']) + ' v ' + str(x['fpl']) for x in gap[:3])})" if gap else ""))
    nob = data["meta"].get("no_odds") or []
    if nob:
        ok.append(f"{len(nob)} GW{gw0} fixture{'s' if len(nob) != 1 else ''} without bookmaker odds (model only): {', '.join(nob)}")
    acc = (data.get("accuracy") or {}).get("summary") or {}
    if acc.get("mae") is not None:
        check(1.0 <= acc["mae"] <= 3.5, f"backtest error {acc['mae']} is in the normal range",
              f"backtest error {acc['mae']} is outside the normal range (1.0 to 3.5)")
    return ok, bad


def mcp_export(data):
    """v6.51: a compact copy of the public projections for the FPL Lab connector (mcp/, a Cloudflare Worker that lets
    Claude and other AI assistants read FPL Lab). Small enough for a free-plan Worker to parse in a few milliseconds.
    Built from data.json after personal data is removed, so it holds nothing about anyone's team."""
    m = data["meta"]
    acc = (data.get("accuracy") or {}).get("summary") or {}
    sh = data.get("season_hist") or {}
    teams = [dict(id=t["id"], name=t["name"], short=t["short"], att=t.get("att_score"), dfn=t.get("def_score"),
                  xgf=t.get("xgf"), xga=t.get("xga"), summary=t.get("summary")) for t in data["teams"]]
    fixtures = [dict(gw=f["gw"], h=f["h"], a=f["a"], lh=f.get("lh"), la=f.get("la"), ko=f.get("ko"),
                     ph=(f.get("book") or {}).get("ph"), pd=(f.get("book") or {}).get("pd"), pa=(f.get("book") or {}).get("pa"))
                for f in data["fixtures"]]
    players = []
    for p in data["players"]:
        ep6 = p.get("ep6") or 0
        sim, se, nx = p.get("sim") or {}, p.get("season") or {}, p.get("next") or {}
        row = dict(id=p["id"], n=p["n"], fn=p.get("fn"), t=p["t"], pos=p["pos"], price=p["price"], own=p.get("own"),
                   st=p.get("st"), news=p.get("news") or None, ep=p.get("ep"), ep6=ep6, cap=p.get("cap"), fpl=p.get("fpl_ep"),
                   haul=(p.get("haul") or [None])[0], blank=sim.get("blank"), p60=p.get("p60"), mins=p.get("mins"),
                   pts=se.get("pts"), g=se.get("goals"), a=se.get("assists"), xg90=se.get("xg90"), xa90=se.get("xa90"),
                   pen=p.get("pen"), pc=(p.get("pc") or {}).get("like"), ph=(sh.get("price") or {}).get(str(p["id"])))
        if p.get("hand"):                               # the coming gameweek's minutes, checked by hand
            row.update(p60=p["hand"]["p60"], mins=p["hand"]["m"], hand=p["hand"]["a"])
        if ep6 >= 2.5 or p.get("hand"):                 # the words only for players anyone would ask about
            row["summary"] = p.get("summary")
            row["why"] = [[w.get("h"), w.get("s")] for w in (p.get("why") or [])[:4]]
            row["bd"] = nx.get("breakdown")
        players.append(row)
    return dict(generated=m.get("generated"), last_gw=m.get("last_gw"), gws=m.get("gws"), first_kickoff=m.get("first_kickoff"),
                model=m.get("model_version"), rules=m.get("rules"),
                accuracy=dict(gws=acc.get("n"), mae=acc.get("mae"), mae_fpl=acc.get("mae_fpl"), wins=acc.get("wins"),
                              cap=acc.get("cap"), cap_fpl=acc.get("cap_fpl"), live=((data.get("live") or {}).get("summary") or {}).get("n")),
                teams=teams, fixtures=fixtures, players=players)


def status_export(data):
    """site/status.json: a few hundred bytes for the timer that starts the data and live runs (timer/, a Cloudflare
    Worker): when the data was made, and the deadlines and kick-offs of the coming six gameweeks plus any match still to be
    played in the one in progress. All times are UTC. Built from data.json alone, so a live run can make it again."""
    m, z = data["meta"], lambda t: pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    kos = {(f["gw"], z(f["ko"])) for f in data["fixtures"] if f.get("ko") and f["gw"] in m["gws"]}
    dls = {d["gw"]: z(d["at"]) for d in m.get("deadlines") or []}
    for g in m["gws"]:                                # data.json from before deadlines were saved in it
        first = min((k for gw, k in kos if gw == g), default=None)
        if g not in dls and first:
            dls[g] = z(pd.Timestamp(first) - pd.Timedelta(90, unit="min"))
    left = {z(f["ko"]) for f in m.get("pending") or [] if f.get("ko")}
    return dict(generated=z(m["generated"]), last_gw=m["last_gw"], next_gw=m["gws"][0],
                deadlines=[dict(gw=g, at=dls[g]) for g in sorted(dls)], kickoffs=sorted({k for _, k in kos} | left))


def push_address():
    """The address of the notification service (push/), or None while it's off. One repository variable, FPL_PUSH_URL, turns
    the whole feature on: the app's switches, news.json and the Worker's own deploy step."""
    url = (os.environ.get("FPL_PUSH_URL") or "").strip().rstrip("/")
    return url if re.fullmatch(r"https://[a-z0-9.-]+", url) else None


def news_export(data):
    """site/news.json: a few kilobytes for the notification service (push/) and the notifications themselves: deadlines, the
    last gameweek whose matches are all in, and FPL's flags as {id: [name, chance of playing in %, words]}. Only players who
    aren't fully available are listed. None while notifications are off. Built from data.json alone, like status.json."""
    m = data["meta"]
    if not m.get("push"):
        return None
    st = status_export(data)
    first = min((d["at"] for d in st["deadlines"]), default="9999")
    # a postponed match (no date yet, or after the next deadline) doesn't hold the review up
    waiting = [p for p in m.get("pending") or [] if p["gw"] == m["last_gw"] and p.get("ko")
               and pd.Timestamp(p["ko"]).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ") < first]
    out = None
    if "official FPL API" in str(m.get("source")):          # without FPL's own news the flags may be old, so none are given
        out = {p["id"]: [p["n"], round(100 * (p["fc"] if p.get("fc") is not None else p["av"][0] if p.get("av") else 0)), news_words(p.get("news"))[:90]]
               for p in data["players"] if p.get("st") not in (None, "a") and (p["st"] != "u" or (p.get("own") or 0) >= 0.1)}
        out = {k: v for k, v in out.items() if v[1] < 100}
    return dict(generated=st["generated"], season=SEASON, last_gw=m["last_gw"], done_gw=m["last_gw"] - (1 if waiting else 0),
                next_gw=st["next_gw"], deadlines=st["deadlines"], out=out)


def main():
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default=SEASON)
    ap.add_argument("--cache", default=None, help="folder to cache downloads in")
    ap.add_argument("--no-live", action="store_true", help="skip the official FPL API overlay")
    ap.add_argument("--team-id", default=os.environ.get("FPL_TEAM_ID") or None, help="your FPL team ID")
    ap.add_argument("--league-id", default=os.environ.get("FPL_LEAGUE_ID") or None, help="mini-league ID for rivals")
    ap.add_argument("--no-odds", action="store_true", help="skip bookmaker odds")
    ap.add_argument("--no-prev", action="store_true", help="skip last season's data")
    ap.add_argument("--offline", action="store_true", help="skip every online extra (Elo, odds, referees, Understat)")
    ap.add_argument("--history", default=str(Path(__file__).resolve().parents[1] / "site" / "history"),
                    help="folder of saved pre-deadline projections")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "site" / "data.json"))
    args = ap.parse_args()

    cache = Path(args.cache) if args.cache else None
    ds = load_core(args.season, cache)
    prev = None if args.no_prev else load_core(PREV_SEASON, cache, cups=False)
    if not args.no_live:
        overlay_api(ds)
    data = build(ds, history=args.history, team_id=args.team_id, league_id=args.league_id, odds=not args.no_odds,
                 prev=prev, cache=cache, online=not args.offline)
    # check first: a run that fails must not touch the saved projections either
    data["meta"]["shift"] = projection_shift(args.history, data)
    passed, failed = sanity_checks(data)
    data["meta"].pop("data_check", None)
    if not failed:
        write_snapshot(args.history, data)
        add_first_odds(args.history, data)
        data["changes"] = run_changes(args.history, data)
        deadline_reminder(data, args.history, os.environ.get("NTFY_TOPIC"), os.environ.get("PAGES_URL"))
    # v6.49: the site is public. A manager's own team, leagues and rivals are loaded on each visitor's device (through
    # the FPL proxy in worker/), so FPL_TEAM_ID only feeds the owner's deadline notification and is never published.
    team_loaded = bool(data.get("my"))
    for k in ("my", "leagues", "rivals"):
        data.pop(k, None)
    matches = data.pop("matches", None)               # its own file: downloaded only when a player's matches are opened
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    data["meta"]["checks"] = dict(passed=passed, failed=failed, at=data["meta"]["generated"])
    if failed:
        # keep yesterday's numbers live; record why, and fail the run so GitHub emails you
        report = dict(at=data["meta"]["generated"], failed=failed, passed=passed)
        if args.history:
            Path(args.history).mkdir(parents=True, exist_ok=True)
            (Path(args.history) / "last_failed.json").write_text(json.dumps(report, indent=1))
        print("Safety net: this run's results look wrong, so the live data was NOT replaced:")
        for f in failed:
            print("  -", f)
        sys.exit(1)
    data = json_safe(data)
    text = json.dumps(data, separators=(",", ":"), default=str, allow_nan=False)
    json.loads(text)                                  # the file must be valid, strict JSON
    out.write_text(text)
    # the AI connector's compact copy (mcp/), the timer's dates (timer/) and the notification service's news (push/); never block the run
    for name, make in (("matches.json", lambda _: matches), ("mcp.json", mcp_export), ("status.json", status_export), ("news.json", news_export)):
        try:
            made = make(data)
            if made is None:                          # news.json while notifications are off
                (out.parent / name).unlink(missing_ok=True); continue
            (out.parent / name).write_text(json.dumps(json_safe(made), separators=(",", ":"), default=str, allow_nan=False))
        except Exception as e:
            print(f"{name} not written:", e)
    acc = data["accuracy"]["summary"] if data["accuracy"] else {}
    print(f"Wrote {out}: {len(data['players'])} players, GW{data['meta']['gws'][0]}-{data['meta']['gws'][-1]}, "
          f"data to GW{data['meta']['last_gw']}. Backtest MAE {acc.get('mae')} vs FPL {acc.get('mae_fpl')}. "
          f"Owner's team for the notification: {'yes' if team_loaded else 'no'} (not published)")


if __name__ == "__main__":
    main()
