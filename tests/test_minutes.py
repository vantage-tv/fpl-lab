"""Minutes checked by hand: who is listened to, what counts, when an answer lapses, and what it does to the numbers.
Run: python tests/test_minutes.py   (no internet; GitHub and FPL are stand-ins)"""
import contextlib
import datetime as dt
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
import flag_watch as W  # noqa: E402
import fpl_engine as E  # noqa: E402
import minutes_check as M  # noqa: E402

DL = dt.datetime(2026, 12, 26, 11, tzinfo=dt.timezone.utc)
NOW = DL - dt.timedelta(hours=3)
OK = "1a2b3c4d"


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        r = fn(*a, **k)
    quiet.log = out.getvalue()
    return r


def body(*rows, head="v1 GW17", before="Team news.\n\n", after=""):
    return before + "```fpl-minutes\n" + "\n".join([head, *(rows or ["none"])]) + "\n```" + after


def person(pos=3, st="a", news="", n="Saka", added=None):
    return dict(n=n, names=[n], pos=pos, st=st, news=news, added=added)


class Parsing(unittest.TestCase):
    def bad(self, text):
        with self.assertRaises(M.Refused):
            M.parse(text)

    def test_the_format(self):
        rows = [f"12 | Saka | start | 80 | {OK}", f"7 | O'Brien-Ødegård Jr. | out | 0 | {OK}"]
        want = (17, [(12, "Saka", "start", 80, OK), (7, "O'Brien-Ødegård Jr.", "out", 0, OK)])
        self.assertEqual(M.parse(body(*rows)), want)
        self.assertEqual(M.parse(body(*rows).replace("\n", "\r\n")), want)       # how GitHub sends it
        self.assertEqual(M.parse(body()), (17, []))                              # an empty list, on purpose

    def test_anything_else_is_refused_whole(self):
        good = f"12 | Saka | start | 80 | {OK}"
        for row in ("12 | Saka | start | 80", "12 | Saka | maybe | 80 | " + OK, "12 | Saka | START | 80 | " + OK, "0 | Saka | start | 80 | " + OK, "-1 | Saka | start | 80 | " + OK,
                    "123456 | Saka | start | 80 | " + OK, "12 | Saka | start | 800 | " + OK, "12 | Saka | start | 8e1 | " + OK, "12 | Saka | start | 80 | 1A2B3C4D", "12 | | start | 80 | " + OK,
                    "12 | " + "x" * 41 + " | start | 80 | " + OK, "12 | Sa|ka | start | 80 | " + OK, "12 | Saka\t | start | 80 | " + OK, "١٢ | Saka | start | 80 | " + OK, " " + good, good + " ", "", "none",
                    "12 | Saka | start | 80 | " + OK + "; rm -rf /"):
            self.bad(body(good, row) if row != good else body(row))
        self.bad(body(good, good))                                               # the same player twice
        for head in ("v2 GW17", "v1 GW0", "v1 GW017", "v1 GW117", "v1 GW17 ", "GW17", "none"):
            self.bad(body(good, head=head))
        for text in (None, "", "GW17", body(good) + "\n" + body(good), body(good)[:-4], body(good, before="`"), body(good) + " " * M.MAX_BODY, {"a": 1}):
            self.bad(text)
        self.assertEqual(len(M.parse(body(*[f"{i} | A | out | 0 | {OK}" for i in range(1, 41)]))[1]), 40)
        self.bad(body(*[f"{i} | A | out | 0 | {OK}" for i in range(1, 42)]))

    def check(self, rows, gw=17, now=NOW, dl=DL, **p):
        people = {12: person(**p), 1: person(pos=1, n="Raya")}
        return M.check(gw, rows, 17, dl, people, now)

    def test_players_gameweek_and_deadline(self):
        mark = M.mark("a", "")
        row = (12, "Saka", "start", 80, mark)
        keep, left = self.check([row, (1, "Raya", "start", 90, mark)])
        self.assertEqual({k: (v["a"], v["m"], v["at"]) for k, v in keep.items()}, {"12": ("start", 80, "2026-12-26T08:00:00Z"), "1": ("start", 90, "2026-12-26T08:00:00Z")})
        self.assertEqual(left, [])
        for bad in ((99, "Saka", "start", 80, mark), (12, "Salah", "start", 80, mark), (12, "Saka", "start", 85, mark), (12, "Saka", "out", 80, mark), (1, "Raya", "bench", 0, mark)):
            with self.assertRaises(M.Refused):
                self.check([row, bad] if bad[0] != 12 else [bad])
        for k in (dict(gw=16), dict(gw=18), dict(now=DL), dict(now=DL + dt.timedelta(minutes=1)), dict(now=DL - dt.timedelta(minutes=9)), dict(dl=None)):
            with self.assertRaises(M.Refused):
                self.check([row], **k)

    def test_news_since_he_was_answered_leaves_only_him_out(self):
        keep, left = self.check([(12, "Saka", "start", 80, M.mark("a", "")), (1, "Raya", "start", 90, M.mark("a", ""))], st="d", news="Knock - 75% chance of playing")
        self.assertEqual((list(keep), left[0][0]), (["1"], "Saka"))

    def test_the_app_and_the_script_agree_on_minutes(self):
        js = re.search(r"const mckFull = (.+);", (ROOT / "site" / "index.html").read_text()).group(1)
        nums = [int(x) for x in re.search(r'\[(0, 90[^\]]+)\]', js).group(1).split(",")]
        self.assertEqual([M.minutes_for(p, "start") for p in (1, 2, 3, 4)], nums[1:])
        self.assertIn('a === "half" ? 45 : a === "bench" ? (p.pos === 1 ? 0 : p.pos === 2 ? 10 : 15) : 0', js)
        self.assertEqual([M.minutes_for(p, a) for a in ("half", "bench", "out") for p in (2, 3, 4)], [45, 45, 45, 10, 15, 15, 0, 0, 0])
        # chances: the app's rule, held just under certainty
        self.assertEqual([M.chances(m, 3) for m in (0, 15, 45, 80)], [(0.0, 0.0), (0.0, 1.0), (0.333, 0.667), (0.95, 0.05)])
        self.assertEqual(M.chances(90, 1), (0.99, 0.01))


class FakeHub:
    """GitHub's answers: permissions by login, and a record of everything asked for."""
    def __init__(self, perms, ids=None):
        self.perms, self.ids, self.calls = perms, ids or {}, []

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        m = re.fullmatch(r"/collaborators/([^/]+)/permission", path)
        if m:
            p = self.perms.get(m[1], "read")
            if isinstance(p, Exception):
                raise p
            return dict(permission=p, user=dict(id=self.ids.get(m[1], len(m[1]))))

    def did(self, method):
        return [c for c in self.calls if c[0] == method]


def user(login, kind="User"):
    return dict(login=login, id=len(login), type=kind)


def event(text, who="boss", by=None, action="opened", title="Minutes check: GW17 (1 player)", n=5, **issue):
    return dict(action=action, sender=user(by or who), issue=dict(number=n, title=title, body=text, user=user(who), created_at="2026-12-26T07:59:00Z", updated_at="2026-12-26T08:00:00Z", **issue))


class Permission(unittest.TestCase):
    ROW = body(f"12 | Saka | start | 80 | {OK}")

    def ask(self, ev, **perms):
        self.hub = FakeHub({"boss": "admin", "mate": "write", **perms})
        return quiet(M.allowed, ev, self.hub)

    def test_an_answer_counts_halfway(self):
        self.assertEqual(M.halfway("start", 3, 0.5, 48), dict(m=64, p60=0.725, p1=0.275))
        self.assertEqual(M.halfway("bench", 3, 0.5, 48), dict(m=32, p60=0.25, p1=0.75))
        self.assertEqual(M.halfway("half", 4, 0.9, 79), dict(m=62, p60=0.7, p1=0.3))
        for a, pos in (("out", 3), ("bench", 1)):
            self.assertEqual(M.halfway(a, pos, 0.9, 80), dict(m=0, p60=0.0, p1=0.0))

    def test_an_answer_never_moves_him_the_wrong_way(self):
        for pos in (2, 3, 4):
            for q, m in ((0.0, 0), (0.1, 13), (0.5, 48), (0.9, 79), (0.97, 84), (1.0, 86)):
                up, down = M.halfway("start", pos, q, m), M.halfway("bench", pos, q, m)
                self.assertTrue(up["m"] >= m and up["p60"] >= q and down["m"] <= m and down["p60"] <= q, (pos, q, m))

    def test_only_people_who_can_write(self):
        self.assertTrue(self.ask(event(self.ROW)))
        self.assertTrue(self.ask(event(self.ROW, "mate")))
        for p in ("read", "triage", "none", "", None, OSError("down"), TimeoutError()):
            self.assertFalse(self.ask(event(self.ROW, "stranger"), stranger=p), p)
        self.assertEqual({c[0] for c in self.hub.calls}, {"GET"})                # asking changes nothing

    def test_the_label_that_comes_with_an_issue_means_nothing(self):
        self.assertFalse(self.ask(event(self.ROW, "stranger", author_association="OWNER")))
        self.assertTrue(self.ask(event(self.ROW, author_association="NONE")))

    def test_both_the_writer_and_the_editor_count(self):
        self.assertFalse(self.ask(event(self.ROW, "stranger", by="boss", action="edited")))      # the owner tidying a stranger's title
        self.assertFalse(self.ask(event(self.ROW, "boss", by="stranger", action="edited")))
        self.assertTrue(self.ask(event(self.ROW, "boss", by="mate", action="edited")))

    def test_odd_accounts(self):
        ev = event(self.ROW); ev["issue"]["user"]["id"] = 999; ev["sender"]["id"] = 999          # the name now belongs to someone else
        self.assertFalse(self.ask(ev))
        ev = event(self.ROW); ev["issue"]["user"]["type"] = ev["sender"]["type"] = "Bot"
        self.assertFalse(self.ask(ev))
        for login in ("../../issues", "a/b", "boss?x", "", None, "-boss", "x" * 40):
            ev = event(self.ROW); ev["issue"]["user"]["login"] = login
            self.assertFalse(self.ask(ev))
            self.assertEqual(self.hub.calls, [])                                 # never even put into an address

    def test_other_issues_are_left_alone(self):
        for ev in (event("Something is broken"), event(None), event(self.ROW, title="Idea"), event(self.ROW, action="closed"), event(self.ROW, pull_request={})):
            self.assertFalse(self.ask(ev))
            self.assertEqual(self.hub.calls, [])


class Workflow(unittest.TestCase):
    """The workflow file itself: nothing from an issue near a command, and no write access before the check."""
    text = (ROOT / ".github" / "workflows" / "minutes.yml").read_text()

    def test_nothing_from_the_issue_is_put_into_a_command(self):
        used = re.findall(r"github\.event\.[\w.]+", self.text)
        self.assertEqual(set(used), {"github.event.issue.title", "github.event.issue.author_association", "github.event.repository.default_branch"})
        self.assertEqual(self.text.count("github.event.issue.title"), 1)
        self.assertRegex(self.text, r"if: \"startsWith\(github\.event\.issue\.title, 'Minutes check: GW'\) && ")
        for run in re.findall(r"run: (.+)", self.text):
            self.assertNotIn("${{", run)
        self.assertEqual(M.TITLE, "Minutes check: GW")

    def test_the_file_can_be_read(self):
        for line in self.text.splitlines():                                     # a second ": " outside quotes makes the whole file invalid
            code = re.sub(r"\s#.*$|\"[^\"]*\"", "", line)
            self.assertLessEqual(code.count(": "), 1, line)
        try:
            import yaml
        except ImportError:
            return
        jobs = yaml.safe_load(self.text)["jobs"]
        self.assertEqual((set(jobs), jobs["save"]["needs"], jobs["allowed"]["permissions"]), ({"allowed", "save"}, "allowed", {"contents": "read"}))
        self.assertEqual(re.findall(r"author_association == '(\w+)'", jobs["allowed"]["if"]), ["OWNER", "COLLABORATOR", "MEMBER"])      # a stranger's issue never starts a runner
        self.assertIn(" && (github", jobs["allowed"]["if"])

    def test_write_access_only_after_the_check(self):
        first, second = self.text.split("\n  save:\n")
        self.assertIn("\npermissions: {}\n", first)
        self.assertNotRegex(first, r"\w+: write")
        self.assertIn("persist-credentials: false", first)
        self.assertIn("if: needs.allowed.outputs.yes == 'true'", second)
        self.assertEqual(sorted(re.findall(r"(\w+): write", second)), ["actions", "contents", "issues"])
        self.assertNotIn("secrets.", self.text)


class Saving(unittest.TestCase):
    """The whole second job, on a local git server."""
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.dir, self.n = Path(d.name), 0
        self.hub = self.dir / "hub.git"
        self.sh("init", "-q", "--bare", "-b", "main", str(self.hub))
        first = self.clone()
        (first / "README").write_text("x"); self.push(first)
        nap = mock.patch.object(M.time, "sleep"); nap.start(); self.addCleanup(nap.stop)
        self.players = [dict(id=12, n="Saka", pos=3, st="a", news=""), dict(id=1, n="Raya", pos=1, st="a", news="")]
        self.live = {}

    def sh(self, *a, cwd=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout

    def clone(self):
        self.n += 1
        to = self.dir / f"run{self.n}"
        self.sh("clone", "-q", self.hub.as_uri(), str(to))
        return to

    def push(self, repo):
        self.sh("add", "-A", cwd=repo); self.sh("commit", "-q", "-m", "x", cwd=repo); self.sh("push", "-q", "origin", "HEAD:main", cwd=repo)

    def saved(self):
        return json.loads(self.sh("show", "main:research/minutes/gw17.json", cwd=self.hub))

    def get(self, url):
        if url == M.FPL:
            return dict(events=[dict(id=17, deadline_time=M.stamp(DL))], elements=[dict(id=p["id"], web_name=p["n"], status=p["st"], news=p["news"], news_added=None, **{}) | self.live.get(p["id"], {}) for p in self.players])
        return dict(meta=dict(gws=[17, 18], season=E.SEASON, deadlines=[dict(gw=17, at=DL.isoformat())]), players=self.players)

    def send(self, text, now=NOW, repo=None, hub=None, **k):
        self.api = hub or FakeHub({"boss": "admin"})
        r = quiet(M.save, event(text, **k), self.api, repo or self.clone(), "main", "https://x/", lambda: now, self.get)
        self.reply = self.api.did("POST")[-1][2]["body"]
        return r

    def row(self, i=12, name="Saka", a="start", m=80, st="a", news=""):
        return f"{i} | {name} | {a} | {m} | {M.mark(st, news)}"

    def test_saved_run_started_answered_and_closed(self):
        self.assertTrue(self.send(body(self.row(), self.row(1, "Raya", "out", 0))))
        s = self.saved()
        self.assertEqual({k: (v["a"], v["m"]) for k, v in s["checks"].items()}, {"12": ("start", 80), "1": ("out", 0)})
        self.assertEqual((s["gw"], s["season"], s["deadline"], s["issue"]), (17, E.SEASON, "2026-12-26T11:00:00Z", 5))
        self.assertNotIn("boss", json.dumps(s))                                  # nobody's name in a public file
        self.assertEqual([c[:2] for c in self.api.calls], [("POST", "/actions/workflows/update.yml/dispatches"), ("POST", "/issues/5/comments"), ("PATCH", "/issues/5")])
        self.assertEqual(self.api.calls[-1][2]["state"], "closed")
        self.assertIn("- Saka: starts (80 minutes)", self.reply); self.assertIn("about 10 minutes", self.reply)
        self.assertEqual(self.sh("log", "--format=%an", "-1", "main", cwd=self.hub).strip(), "fpl-lab-bot")

    def test_a_refused_list_changes_nothing_and_never_repeats_the_message(self):
        for text, now in ((body("12 | @everyone ::error:: $(id) | start | 80 | " + OK), NOW), (body("nonsense <script>"), NOW), (body(self.row()), DL), (body(self.row(), head="v1 GW18"), NOW)):
            self.assertFalse(self.send(text, now))
            self.assertIn("Nothing was saved.", self.reply)
            self.assertFalse(any(x in self.reply + quiet.log for x in ("@", "$(", "<script", "::error::")))
            self.assertEqual([c[1] for c in self.api.did("POST")], ["/issues/5/comments"])       # no data run
            self.assertEqual(self.api.did("PATCH")[0][2]["state"], "closed")
        self.assertNotIn("minutes", self.sh("ls-tree", "-r", "--name-only", "main", cwd=self.hub))

    def test_news_fpl_has_added_since(self):
        self.live = {12: dict(status="d", news="Knock - 50% chance of playing")}
        self.assertTrue(self.send(body(self.row(), self.row(1, "Raya", "start", 90))))
        self.assertEqual(list(self.saved()["checks"]), ["1"])
        self.assertIn("- Saka: FPL’s news about him isn’t what the app showed you", self.reply)

    def test_numbers_without_a_season_are_refused_not_lost(self):
        real = self.get
        self.get = lambda url: (lambda d: (d.get("meta", {}).pop("season", None), d)[1])(real(url))
        self.assertFalse(self.send(body(self.row())))
        self.assertIn("after the next update", self.reply)

    def test_each_list_replaces_the_one_before(self):
        self.send(body(self.row(), self.row(1, "Raya", "start", 90)))
        self.send(body(self.row(a="half", m=45)), action="edited")
        self.assertEqual({k: v["a"] for k, v in self.saved()["checks"].items()}, {"12": "half"})
        self.send(body(), action="edited")
        self.assertEqual(self.saved()["checks"], {})
        self.assertIn("our model’s own minutes count", self.reply)

    def test_the_list_written_later_wins_whichever_is_handled_first(self):
        self.send(body(self.row(a="out", m=0)), action="edited")                 # written 08:00
        before = self.saved()
        self.assertTrue(self.send(body(self.row()), n=4))                        # written 07:59, handled second
        self.assertEqual(self.saved(), before)
        self.assertIn("a newer list has already been saved", self.reply)
        self.assertFalse(any("dispatches" in c[1] for c in self.api.calls))

    def test_a_push_in_between_is_fine(self):
        other, real, left = self.clone(), M.git, [2]
        def busy(root, *a):
            if a[0] == "push" and left[0]:
                left[0] -= 1
                (other / f"file{left[0]}").write_text("y"); self.push(other)      # a data run saves its files first
            return real(root, *a)
        with mock.patch.object(M, "git", busy):
            self.assertTrue(self.send(body(self.row())))
        files = self.sh("ls-tree", "-r", "--name-only", "main", cwd=self.hub).split()
        self.assertEqual(sorted(files), ["README", "file0", "file1", "research/minutes/gw17.json"])

    def test_when_something_breaks_he_is_told(self):
        def down(url):
            return None
        api = FakeHub({"boss": "admin"})
        self.assertFalse(quiet(M.save, event(body(self.row())), api, self.clone(), "main", "https://x/", lambda: NOW, down))
        self.assertIn("couldn’t be read", api.did("POST")[0][2]["body"])
        with mock.patch.object(M, "commit", side_effect=RuntimeError("no")):
            self.assertIsNone(self.send(body(self.row())))
        self.assertIn("went wrong at our end", self.reply)
        class NoRun(FakeHub):
            def call(self, method, path, body=None):
                if "dispatches" in path:
                    raise OSError("403")
                return super().call(method, path, body)
        self.assertTrue(self.send(body(self.row()), hub=NoRun({"boss": "admin"})))
        self.assertIn("The next data run will pick this up", self.reply)

    def test_fpl_down_uses_our_own_copy(self):
        real = self.get
        self.get = lambda url: None if url == M.FPL else real(url)
        self.assertTrue(self.send(body(self.row())))
        self.assertEqual(list(self.saved()["checks"]), ["12"])


class Reminder(unittest.TestCase):
    """The owner's notification a day before the deadline follows the answers, not the flag they replaced."""
    def test_answers_replace_flags_and_rotation(self):
        p = lambda i, n, st="a", rot=1.0, **k: dict(id=i, n=n, st=st, ep=[float(9 - i)], cap=9.0 - i, next=dict(rot=rot), **k)
        D = dict(meta=dict(gws=[17], first_kickoff="2026-12-26T12:30:00Z"), my=dict(ids=[1, 2, 3, 4, 5]), players=[
            p(1, "One"), p(2, "Two", "d", hand=dict(a="start")), p(3, "Three", hand=dict(a="out")), p(4, "Four", rot=0.5, hand=dict(a="bench")), p(5, "Five", "d")])
        with tempfile.TemporaryDirectory() as d, mock.patch("requests.post") as post:
            quiet(E.deadline_reminder, D, d, "topic", now=pd.Timestamp(DL) - pd.Timedelta(20, unit="h"))
        self.assertIn("Watch: Five doubtful, Three not expected to play, Four not expected to start", post.call_args.kwargs["data"].decode())


class Lapse(unittest.TestCase):
    def on(self, a="start", then=("a", "", None), now=("a", "", None), out=False, at=NOW, gw=17, **saved):
        s = dict(gw=17, season=E.SEASON, checks={"12": dict(n="Saka", a=a, m=80, at="2026-12-25T10:00:00Z", news=M.mark(*then[:2]), added=then[2])}); s.update(saved)
        r = M.standing(s, gw, E.SEASON, DL, at, {12: dict(pos=3, st=now[0], news=now[1], added=now[2], out=out)})
        self.assertEqual(len(r[0]) + len(r[1]) <= 1, True)
        return bool(r[0]), (r[1][0]["why"] if r[1] else None)

    def test_rules(self):
        knock = ("d", "Knock - 75% chance of playing", "2026-12-24T09:00:00.123456Z")
        self.assertEqual(self.on(), (True, None))
        self.assertEqual(self.on(then=knock, now=knock), (True, None))                                   # the doubt was known: the answer replaces it
        self.assertFalse(self.on(now=knock)[0])                                                          # a new flag
        self.assertFalse(self.on(then=knock)[0])                                                         # a flag lifted is news too
        self.assertFalse(self.on(then=knock, now=("d", "Knock - 25% chance of playing", knock[2]))[0])
        self.assertFalse(self.on(then=knock, now=(*knock[:2], "2026-12-26T07:00:00Z"))[0])               # changed and changed back
        self.assertTrue(self.on(then=(*knock[:2], None), now=knock)[0])                                  # FPL's date wasn't known then: go by the news
        inj = ("i", "Thigh injury - Expected back 27 Dec", None)
        self.assertEqual(self.on(then=inj, now=inj, out=True), (False, "FPL says he’s out"))             # FPL's out always wins, however old
        self.assertTrue(self.on("out", then=inj, now=inj, out=True)[0])

    def test_never_after_the_deadline_or_for_another_gameweek(self):
        self.assertEqual(self.on(at=DL), (False, None))
        self.assertEqual(self.on(gw=18), (False, None))
        self.assertEqual(self.on(season="2025-2026"), (False, None))
        for junk in (None, [], dict(gw=17), "x"):
            self.assertEqual(M.standing(junk, 17, E.SEASON, DL, NOW, {}), ({}, []))
        self.assertEqual(M.standing(dict(gw=17, season=E.SEASON, checks={"12": dict(a="rm")}), 17, E.SEASON, None, NOW, {}), ({}, []))


class FplDates(unittest.TestCase):
    def test_the_date_on_the_news_survives_the_live_overlay(self):
        """Our match source's news_added column is empty, which pandas reads as numbers: FPL's dates were turned into nothing."""
        players = pd.DataFrame([dict(id=12, team=1, status="a", news=float("nan"), news_added=float("nan"), now_cost=5.0)])
        up = pd.DataFrame([dict(event=16, team_h=1, team_a=2, finished=True, kickoff=pd.Timestamp(DL))])
        live = dict(events=[], elements=[dict(id=12, status="d", news="Knock", news_added="2026-12-26T07:00:00Z", now_cost=51)])
        with mock.patch.object(E, "fpl_session") as s:
            s.return_value.get.return_value.json.side_effect = [live, []]
            ds = NS(players=players, fixtures=up)
            quiet(E.overlay_api, ds)
        p = ds.players.iloc[0]
        self.assertEqual((p["status"], p["news"], p["news_added"], p["now_cost"]), ("d", "Knock", "2026-12-26T07:00:00Z", 5.1))


def small_world():
    """Two clubs, two gameweeks to play: a forward who takes the penalties, a midfielder next in line, and a doubtful defender."""
    up = pd.DataFrame([dict(id=f"m{g}", event=g, team_h=1 + (g % 2), team_a=2 - (g % 2), kickoff=pd.Timestamp(DL) + pd.Timedelta(90 + 10080 * (g - 17), unit="min"), finished=False) for g in (17, 18)])
    players = pd.DataFrame([dict(id=1, team=1, element_type=4, status="a", news="", news_added=None, chance_of_playing_next_round=None, penalties_order=1, web_name="Nine"),
                            dict(id=2, team=1, element_type=3, status="a", news="", news_added=None, chance_of_playing_next_round=None, penalties_order=2, web_name="Ten"),
                            dict(id=3, team=1, element_type=2, status="d", news="Knock - 50% chance of playing", news_added=None, chance_of_playing_next_round=50, penalties_order=None, web_name="Three"),
                            dict(id=4, team=2, element_type=3, status="i", news="Out", news_added=None, chance_of_playing_next_round=0, penalties_order=None, web_name="Hurt")])
    ds = NS(fixtures=up, players=players, hist=pd.DataFrame(columns=["element", "event", "yellow_cards"]), deadlines={17: pd.Timestamp(DL)})
    tm = dict(mu_h=1.5, mu_a=1.3, att={1: 1.0, 2: 1.0}, dfn={1: 1.0, 2: 1.0}, gen={1: 1.0, 2: 1.0}, pen={1: 0.2, 2: 0.1})
    season = dict(mins=1200, apps=15, starts=14)
    rates = {i: dict(E.default_rates(p), p60=q, p1=round(0.95 - q, 2), emins=q * 85.5 + (0.95 - q) * 22.3, season=season, share_g=g, share_a=0.1) for i, p, q, g in ((1, 4, 0.9, 0.4), (2, 3, 0.5, 0.15), (3, 2, 0.8, 0.05), (4, 3, 0.8, 0.2))}
    return ds, tm, rates


class InTheEngine(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.dir = Path(d.name)
        self.ds, self.tm, self.rates = small_world()

    def file(self, **answers):
        news = {str(p.id): M.mark(p.status, p.news) for p in self.ds.players.itertuples()}
        (self.dir / "gw17.json").write_text(json.dumps(dict(gw=17, season=E.SEASON, checks={k[1:]: dict(n="x", a=a, m=0, at="2026-12-26T07:30:00Z", news=news[k[1:]], added=None) for k, a in answers.items()})))
        return quiet(E.hand_checks, self.ds, [17, 18], self.dir, pd.Timestamp(NOW))

    def project(self, hand):
        with mock.patch.object(E, "fixture_lambdas", lambda tm, h, a, venue=None, gw=None: (1.5, 1.3)):
            return {it["p"]["id"]: it for it in E.project(self.ds, self.tm, self.rates, {}, [17, 18], simulate_gws=True, hand=hand)}

    def test_which_answers_count(self):
        on, off = self.file(_1="out", _3="start", _4="start")
        self.assertEqual({k: (v["a"], v["m"], v["p60"]) for k, v in on.items()}, {1: ("out", 0, 0.0), 3: ("start", 85, 0.95)})
        self.assertEqual([(x["id"], x["why"]) for x in off], [(4, "FPL says he’s out")])
        self.ds.players.loc[self.ds.players.id == 3, "news"] = "Knock - 25% chance of playing"
        self.assertEqual([x["id"] for x in quiet(E.hand_checks, self.ds, [17], self.dir, pd.Timestamp(NOW))[1]], [3, 4])
        self.assertEqual(quiet(E.hand_checks, self.ds, [17], self.dir, pd.Timestamp(DL)), ({}, []))
        self.assertEqual(quiet(E.hand_checks, self.ds, [18], self.dir, pd.Timestamp(NOW)), ({}, []))
        for junk in ("", "[1]", '{"gw": 17, "season": "2026-2027", "checks": {"x": 1}}', '{"gw": 17, "checks": 5}'):
            (self.dir / "gw17.json").write_text(junk)
            self.assertEqual(quiet(E.hand_checks, self.ds, [17], self.dir, pd.Timestamp(NOW)), ({}, []))     # never stops a run

    def test_this_gameweek_only_and_through_everything(self):
        a, b = self.project({}), self.project(self.file(_1="out", _3="start")[0])
        self.assertEqual((b[1]["ep"][0], b[1]["ep"][1]), (0.0, a[1]["ep"][1]))
        self.assertEqual(float(b[1]["sims"][0].max()), 0.0)
        self.assertGreater(b[3]["ep"][0], 1.7 * a[3]["ep"][0])                              # FPL's 50% no longer halves it
        self.assertLessEqual(b[3]["ep"][0], b[3]["epf"][0] + 0.01)                          # nor does he pass 88 minutes' worth
        self.assertAlmostEqual(float(b[3]["sims"][0].mean()), b[3]["ep"][0], delta=0.2)
        self.assertGreater(b[2]["ep"][0], a[2]["ep"][0])                                    # next in line for penalties
        for i in a:                                                                         # the model's own figures stay as they were
            self.assertEqual((a[i]["ep"][1], a[i]["epf"][1], a[i]["av"], a[i]["r"]["p60"]), (b[i]["ep"][1], b[i]["epf"][1], b[i]["av"], b[i]["r"]["p60"]))
        self.assertEqual([a[i]["epf"][0] for i in (1, 4)], [b[i]["epf"][0] for i in (1, 4)])
        self.assertGreater(b[2]["epf"][0], a[2]["epf"][0])                                  # "if he plays 88 minutes" includes the penalties that are now his
        m = E.hand_model(a[3])
        self.assertEqual((m["p60"], m["ep"]), (round(0.8 * E.FLAG_CHANCE[50], 3), a[3]["ep"][0]))

    def test_minutes_and_points_match_the_button_he_tapped(self):
        for a in ("start", "half", "bench"):
            it = self.project(self.file(_2=a)[0])[2]
            m, full = M.minutes_for(3, a), it["epf"][0]
            q = max(0, min(1, (m - 30) / 45))
            self.assertAlmostEqual(it["ep"][0], 2 * q + (1 - q) + max(0, full - 2) * m / 88, delta=0.4)

    def test_what_his_page_says(self):
        h = dict(a="start", m=80, at="2026-12-26T00:30:00Z")
        self.assertEqual(E.hand_words(h), "Minutes checked by hand on 26 Dec: he should start. We go halfway from our own estimate, which makes 80 minutes.")
        self.assertIn("so we count no minutes", E.hand_words(dict(h, a="bench", m=0)))
        self.assertEqual(E.starts_line(dict(games=16, starts=2), [False] * 5, None), "He hasn’t started any of the last 5 league games.")

    def data(self):
        hand = dict(a="out", m=0, p60=0.0, p1=0.0, at="2026-12-26T07:30:00Z", model=dict(p60=0.8, m=70, ep=4.0))
        ps = [dict(id=1, n="Nine", t=1, pos=4, ep=[0.0, 4.1], ep6=4.1, price=9.0, own=5.0, fpl_ep=3.0, p60=0.9, mins=79, av=[1.0, 1.0], next=dict(rot=0.9), hand=hand, summary="s", st="a"),
              dict(id=2, n="Ten", t=1, pos=3, ep=[3.2, 3.0], ep6=6.2, price=6.0, own=5.0, fpl_ep=2.0, p60=0.5, mins=50, av=[1.0, 1.0], next=dict(rot=1.0), st="a")]
        return dict(meta=dict(generated="2026-12-26T08:00+00:00", gws=[17], model_version="x", hand=dict(n=1, moved={2: 3.0}), deadlines=[dict(gw=17, at=DL.isoformat())]), players=ps, fixtures=[], teams=[])

    def test_the_record_keeps_both(self):
        D = self.data()
        quiet(E.write_snapshot, self.dir, D)
        s = json.loads((self.dir / "gw17.json").read_text())
        self.assertEqual((s["proj"]["1"][0], s["hand"]["1"]["ep"], s["hand"]["1"]["model"]["ep"], s["moved"]), (0.0, 0.0, 4.0, {"2": 3.0}))
        f = quiet(W.save_flags, D, None, lambda: NOW, self.dir / "flags")
        self.assertEqual((f["starters"]["1"][2], f["hand"]), (0.81, {"1": ["out", 0, 0.0]}))                # our starters stay the model's
        row = {p["id"]: p for p in E.mcp_export(D)["players"]}
        self.assertEqual((row[1]["p60"], row[1]["mins"], row[1]["hand"], row[1]["summary"], "hand" in row[2]), (0.0, 0, "out", "s", False))
        for p in D["players"]:
            p.pop("hand", None)
        quiet(E.write_snapshot, self.dir / "plain", D)
        self.assertNotIn("hand", json.loads((self.dir / "plain" / "gw17.json").read_text()))
        # once it's been played: scored as published, with the model alone beside it
        self.ds.fixtures.loc[self.ds.fixtures.event == 17, "finished"] = True
        self.ds.hist = pd.DataFrame([dict(element=1, event=17, event_points=2, minutes=70, yellow_cards=0), dict(element=2, event=17, event_points=3, minutes=90, yellow_cards=0)])
        rec = E.hand_record(self.dir, self.ds)
        self.assertEqual(rec, [dict(gw=17, id=1, n="Nine", a="out", hand=[0.0, 0.0], model=[0.8, 4.0], was=[70, 2])])
        scored = []
        def score(df, k):
            scored.append(dict(zip(df.id, df.ours)))
            return dict(gw=k, mae=float((df.ours - df.pts).abs().mean())), None
        with mock.patch.object(E, "at_cutoff"), mock.patch.object(E, "simple_average", return_value={}), mock.patch.object(E, "summarise", return_value={}), mock.patch.object(E, "score_week", score):
            w = E.live_record(self.dir, self.ds)["weeks"][0]
        self.assertEqual(scored, [{1: 0.0, 2: 3.2}, {1: 4.0, 2: 3.0}])
        self.assertEqual((w["hand"], w["mae"], w["mae_model"]), (1, 1.1, 1.0))
        out = self.dir / "r" / "report.md"
        quiet(M.report, dict(meta=dict(hand=dict(record=rec))), out)
        self.assertIn("| Everyone | 1 | 1.000 | 0.040 | 2.00 | 2.00 | 0.00 | 4.00 | 2.00 |", out.read_text())
        self.assertIsNone(quiet(M.report, dict(meta={}), out))

    def test_a_double_gameweek_is_not_scored(self):
        fx = self.ds.fixtures; fx["event"], fx["finished"] = 17, True
        (self.dir / "gw17.json").write_text(json.dumps(dict(gw=17, hand={"1": dict(a="out", p60=0, ep=0, model=dict(p60=1, ep=1))})))
        self.ds.hist = pd.DataFrame([dict(element=1, event=17, event_points=2, minutes=70)])
        self.assertEqual(E.hand_record(self.dir, self.ds), [])


if __name__ == "__main__":
    unittest.main()
