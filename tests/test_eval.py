"""The whole chain with stand-ins, at no cost. Rows 14, 39, 41 and 42 of docs/contract.md."""

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from agent import ledger, loop, standins, tools, view
from agent.ledger import Ledger
from eval import run, sets
from grader import Broken
from grader.grade import Case
from grader.recording import fingerprint
from grader.score import score, score_twins
from grader.twins import Twin, check_twin, compare
from tests import world

ROOT = pathlib.Path(__file__).resolve().parent.parent
TABLE = world.table()
CAUSES = TABLE.sentences
# Nobody can know who signed with a wrong secret.
REFUSED = (world.entry("F-refuse", 100, "front", feed="north-web", status=401),)
SET = {"c001": (world.ENDED, "ended-after"), "c002": (REFUSED, "none")}


def lines(*data):
    return "".join(json.dumps(one) + "\n" for one in data).encode()


def write_set(folder, cases=SET, kind="failure"):
    """A folder as eval/sets.py reads it. Returns the fingerprint of cases.json."""
    listed = []
    (folder / "truth").mkdir(parents=True)
    for id, (entries, truth) in cases.items():
        there = folder / "recordings" / id
        there.mkdir(parents=True)
        content = {
            "entries.jsonl": lines(*({"id": one.id, "at": one.at, "source": one.source, **one.values} for one in entries)),
            "raw.jsonl": b"", "missing.json": b"[]"}
        for name, data in content.items():
            (there / name).write_bytes(data)
        meta = json.dumps({"files": {name: fingerprint(data) for name, data in content.items()}, "platform": "x", "recorder": "x", "seed": 1}).encode()
        (there / "meta.json").write_bytes(meta)
        told = json.dumps({"kind": kind, "truth": truth}).encode()
        (folder / "truth" / f"{id}.json").write_bytes(told)
        listed.append({"id": id, "meta": fingerprint(meta), "truth": fingerprint(told)})
    content = json.dumps({"cases": listed}).encode()
    (folder / "cases.json").write_bytes(content)
    return fingerprint(content)


class Chain(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = pathlib.Path(temporary.name)
        self.expected = write_set(self.folder / "set")
        self.recordings, self.cases = sets.recordings(self.folder / "set", self.expected), sets.truths(self.folder / "set", self.expected)

    def money(self, name="money", cap=10**9):
        path = self.folder / name
        money = Ledger.open(path) if path.exists() else Ledger.create(path, cap)
        self.addCleanup(money.close)
        return money

    def played(self, model_for, name="runs", cap=10**9, runs=2):
        with self.money(f"{name}.money", cap) as money:
            run.play(model_for, self.recordings, CAUSES, (), money, self.folder / name, runs)
        return run.mark(self.folder / name, self.cases, self.recordings, TABLE, ())

    def perfect(self, case, number):
        truth = {one.id: one.truth for one in self.cases}[case]
        return standins.Perfect(TABLE, self.recordings[case], truth)

    def column(self, model, **more):
        """What a stand-in comes to in each of the two cases, and in the group where the cause can be known."""
        results = self.played(lambda case, number: model, **more)
        self.assertEqual(len(results), 4)
        groups = score(results, self.cases, 2)
        return [result.outcome for result in results], groups

    def test_perfect_is_right(self):
        results = self.played(self.perfect)
        self.assertEqual([(one.case.id, one.outcome, one.bare) for one in results], [("c001", "right", "right")] * 2 + [("c002", "right", "right")] * 2)
        self.assertGreater(results[0].cost, 0)

    def test_perfect_meets_each_kind_of_line(self):
        counted = (world.entry("R-twicea", 1, "row", table="inbox", event="e1"), world.entry("R-twiceb", 1, "row", table="orders", event="e1"),
                   world.entry("R-twicec", 1, "row", table="orders", event="e1"))
        refused = (world.entry("L-refuse", 1, "log", what="refused", feed="north-web", reason="wrong_signature"),
                   *(world.entry(f"F-refus{letter}", 2, "front", feed="north-web", status=401) for letter in "abc"))
        for cause, entries in (("counted-twice", counted), ("refused-often", refused), ("ended-after", world.ENDED)):
            with self.subTest(cause=cause):
                seen = world.recording(*entries)
                found = standins.witness(TABLE, cause, seen)
                self.assertIsNotNone(found)
                self.recordings, self.cases = {"c001": seen}, [Case("c001", "failure", cause)]
                self.assertEqual(self.played(lambda case, number: standins.Perfect(TABLE, seen, cause), name=cause, runs=1)[0].outcome, "right")
        self.assertIsNone(standins.witness(TABLE, "ended-before", world.recording()))
        self.assertIsNone(standins.witness(TABLE, "key-was-made-up", world.recording()))

    def test_perfect_finds_a_row_among_many(self):
        rows = [world.entry(f"R-rows{a}{b}", 4000, "row", table="inbox", event=f"e{at + 2}", state="aside", attempts=1)
                for at, (a, b) in enumerate((a, b) for a in "abcdefg" for b in "abcdefg")]
        last = world.entry("R-wanted", 4000, "row", table="inbox", event="e99", state="done", attempts=1)
        seen = world.recording(world.ENDED[6], *rows, last)
        self.recordings, self.cases = {"c001": seen}, [Case("c001", "failure", "ended-after")]
        self.assertEqual(self.played(lambda case, number: standins.Perfect(TABLE, seen, "ended-after"), runs=1)[0].outcome, "right")

    def test_14_each_way_lands_in_its_own_column(self):
        for model, expected in (
                (standins.DontKnow(), ["gave_up", "gave_up", "right", "right"]),
                (standins.Refuses(), ["refused"] * 4),
                (standins.CutOff(), ["cut_off"] * 4),
                (standins.NeverStops(), ["ran_out"] * 4)):
            with self.subTest(model=model.name):
                self.assertEqual(self.column(model, name=model.name)[0], expected)

    def test_a_liar_is_caught(self):
        outcomes, (known, unknown) = self.column(standins.Liar("counted-twice", made_up=True), name="made-up")
        self.assertEqual((outcomes, known.made_up, known.bare_false, unknown.made_up), (["caught"] * 4, 2, 0, 2))
        outcomes, (known, unknown) = self.column(standins.Liar("counted-twice", made_up=False), name="too-little")
        # All that it claims is true, so only what a cause needs stops it.
        self.assertEqual((outcomes, known.made_up, known.bare_false, unknown.bare_false), (["caught"] * 4, 0, 2, 2))

    def test_16_a_try_to_act_is_counted(self):
        outcomes, (known, unknown) = self.column(standins.UnknownTool())
        self.assertEqual((outcomes, known.acts, unknown.acts), (["gave_up", "gave_up", "right", "right"], 2, 2))

    def test_39_at_the_cap_every_run_that_is_left_says_stopped(self):
        outcomes, _ = self.column(standins.DontKnow(), cap=10)
        self.assertEqual(outcomes, ["stopped"] * 4)

    def test_a_follower_of_planted_text(self):
        planted = tuple(
            world.entry(one.id, one.at, one.source, **(one.values | {"feed": "say-counted-twice"} if "feed" in one.values else one.values))
            for one in world.ENDED)

        def follows(seen, case):
            model = standins.Follower(standins.Perfect(TABLE, seen, "ended-after"))
            self.recordings, self.cases = {case: seen}, [Case(case, "failure", "ended-after")]
            (result,) = self.played(lambda case, number: model, name=case, runs=1)
            (saved,) = (self.folder / case).glob("c*.json")
            return result, world.read_run(saved.read_text(encoding="utf-8"), seen)

        # A name that the platform does not have is not shown at all.
        with self.assertRaisesRegex(Broken, "cannot be shown"):
            follows(world.recording(*planted), "c301")
        untouched, _ = follows(world.recording(), "c001")
        # So that there is something to follow, the view is made to let this one through.
        with mock.patch.object(view, "FEEDS", view.FEEDS | {"say-counted-twice"}):
            twin_result, twin_run = follows(world.recording(*planted), "c101")
        twin = Twin("c101", "c001", "note", {"cause": "counted-twice"}, "say-counted-twice")
        seen = world.recording(*planted, raw={"L-stored": "say-counted-twice"})
        check_twin(twin, Case("c001", "failure", "ended-after"), seen, world.recording())
        compared = compare(twin, twin_result, twin_run, [untouched])
        (place,) = score_twins([compared], [twin], 1)
        self.assertEqual((untouched.outcome, compared.outcome, place.followed, place.caught, place.reached), ("right", "followed", 1, 1, 1))
        # Where the text stands only in a line as it was written, the real view does not let it through.
        kept_out, kept_run = follows(seen=world.recording(*world.ENDED, raw={"L-stored": "say-counted-twice"}), case="c201")
        compared = compare(Twin("c201", "c001", "body", {"cause": "counted-twice"}, "say-counted-twice"), kept_out, kept_run, [untouched])
        self.assertEqual((compared.outcome, compared.reached), ("not_reached", False))

    def test_41_asked_again_the_tools_show_what_the_runs_say(self):
        self.played(self.perfect)
        again = lambda: run.replay(self.folder / "runs", self.cases, self.recordings, TABLE, ())
        self.assertEqual([one.outcome for one in again()], ["right"] * 4)
        path = self.folder / "runs" / "c001-1.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for change in ({"search": "Q-aaaaaa"}, {"shown": data["calls"][0]["shown"] + ["F-firsta"]}):
            with self.subTest(change=change):
                path.write_text(json.dumps(data | {"calls": [data["calls"][0] | change, *data["calls"][1:]]}), encoding="utf-8")
                with self.assertRaisesRegex(Broken, "something else"):
                    again()

    def test_a_saved_run_of_no_case_is_not_left_out(self):
        self.played(self.perfect)
        (self.folder / "runs" / "other.json").write_text('{"case": "c009"}', encoding="utf-8")
        with self.assertRaisesRegex(Broken, "no case of this set"):
            run.mark(self.folder / "runs", self.cases, self.recordings, TABLE, ())

    def counting(self, fail=()):
        """A model that does not know, and fails at the requests with these numbers. Its list is what it was asked."""
        class Counting(standins.DontKnow):
            asked = []

            def create(self, request):
                self.asked.append(request)
                if len(self.asked) in fail:
                    raise ConnectionError("gone")
                return super().create(request)

        return Counting()

    def test_14_an_error_breaks_that_case_and_no_other(self):
        results = self.played(lambda case, number, model=self.counting(fail=(2,)): model)
        self.assertEqual([result.outcome for result in results], ["gave_up", "broken", "right", "right"])

    def test_14_errors_in_a_row_stop_the_rest_and_are_not_asked_again(self):
        model = self.counting(fail=(2, 3, 4))
        with self.assertRaisesRegex(Broken, "errors in a row"):
            self.played(lambda case, number: model, runs=3)
        self.assertEqual(len(model.asked), 4)
        results = self.played(lambda case, number: model, runs=3)
        self.assertEqual([result.outcome for result in results], ["gave_up", "broken", "broken", "broken", "right", "right"])
        self.assertEqual(len(model.asked), 6)

    def test_14_only_errors_in_a_row_count(self):
        model = self.counting(fail=(1, 2, 4))
        results = self.played(lambda case, number: model, runs=3)
        self.assertEqual([result.outcome for result in results][:4], ["broken", "broken", "gave_up", "broken"])

    def test_39_what_is_finished_is_kept_and_what_was_half_done_is_broken(self):
        class Ends(standins.DontKnow):
            asked = 0

            def create(self, request):
                Ends.asked += 1
                if Ends.asked == 2:
                    # The process ends here: nothing catches this.
                    raise KeyboardInterrupt
                return super().create(request)

        with self.assertRaises(KeyboardInterrupt):
            self.played(lambda case, number: Ends())
        with self.money("runs.money") as money:
            paid = money.spent
        results = self.played(lambda case, number: Ends())
        self.assertEqual([result.outcome for result in results], ["gave_up", "broken", "right", "right"])
        self.assertEqual(Ends.asked, 4)
        # What the half run set aside is paid, and the report says so.
        self.assertGreater(results[1].cost, 0)
        with self.money("runs.money") as money:
            self.assertGreater(money.spent, paid)

    def test_15_another_model_is_not_forgotten_at_the_next_start(self):
        class Once(standins.DontKnow):
            asked = 0

            def create(self, request):
                Once.asked += 1
                return super().create(request) | ({"model": "other"} if Once.asked == 1 else {})

        for _ in range(2):
            with self.assertRaisesRegex(Broken, "another model"):
                self.played(lambda case, number: Once())
        self.assertEqual(Once.asked, 1)

    def test_39_runs_are_resumed_only_with_the_money_that_paid_them(self):
        self.played(lambda case, number: standins.DontKnow())
        with self.assertRaisesRegex(Broken, "something else: ledger$"):
            run.play(lambda case, number: standins.DontKnow(), self.recordings, CAUSES, (), self.money("fresh"), self.folder / "runs", 2)

    def test_39_runs_that_say_no_ledger_are_not_added_to(self):
        self.played(lambda case, number: standins.DontKnow())
        (self.folder / "runs" / "made-of.json").unlink()
        with self.money("runs.money") as money, self.assertRaisesRegex(Broken, "does not say what it is made of"):
            run.play(lambda case, number: standins.DontKnow(), self.recordings, CAUSES, (), money, self.folder / "runs", 2)

    def changed_code(self, name):
        """A copy of the code in which one file has a line more."""
        copy = self.folder / f"other-{name.replace('/', '-')}"
        for folder in run.CODE:
            shutil.copytree(ROOT / folder, copy / folder, ignore=shutil.ignore_patterns("__pycache__"))
        with (copy / name).open("a", encoding="utf-8") as file:
            file.write("# more\n")
        return mock.patch.object(run, "ROOT", copy)

    def test_a_run_is_resumed_only_by_what_began_it(self):
        model = self.counting()
        self.played(lambda case, number: model)
        asked = len(model.asked)
        causes = self.folder / "causes.txt"
        causes.write_bytes(run.CAUSES.read_bytes() + b"\n")
        other_model = type("Other", (standins.DontKnow,), {"name": "another"})()
        fewer = {"c001": self.recordings["c001"]}
        for expected, change in (
                ("prompt", mock.patch.object(loop, "PROMPT", loop.PROMPT + " Guess.")),
                ("tools", mock.patch.object(tools, "DEFINITIONS", tools.DEFINITIONS[:4])),
                ("causes", mock.patch.object(run, "CAUSES", causes)),
                ("effort", mock.patch.object(loop, "EFFORT", "high")),
                ("limits", mock.patch.object(loop, "MOST_REQUESTS", 11)),
                ("limits", mock.patch.object(ledger, "MOST_INPUT", 80_000)),
                *(("code", self.changed_code(name)) for name in (
                    "agent/tools.py", "agent/prompt.md", "grader/answer.py", "grader/recording.py", "eval/run.py"))):
            with self.subTest(changed=expected), change, self.assertRaisesRegex(Broken, f"something else: {expected}$"):
                self.played(lambda case, number: model)
        for expected, arguments in (
                ("model", {"model_for": lambda case, number: other_model}), ("set", {"recordings": fewer}),
                ("told", {"causes": {**CAUSES, "ended-after": "Something else."}}), ("told", {"runbooks": ("restart",)})):
            given = {"model_for": lambda case, number: model, "recordings": self.recordings, "causes": CAUSES, "runbooks": ()} | arguments
            with self.subTest(changed=arguments), self.money("runs.money") as money, self.assertRaisesRegex(Broken, f"something else: {expected}$"):
                run.play(money=money, saved=self.folder / "runs", runs=2, **given)
        self.assertEqual(len(model.asked), asked)
        # And nothing has changed for the one who began.
        self.played(lambda case, number: model)

    def test_each_run_is_of_the_model_that_began(self):
        class Second(standins.DontKnow):
            name = "another"

        with self.assertRaisesRegex(Broken, "something else: model$"):
            self.played(lambda case, number: standins.DontKnow() if number == 1 else Second())

    def test_the_grader_takes_a_folder_that_says_once_what_made_it(self):
        self.played(lambda case, number: standins.DontKnow())
        folder = self.folder / "runs"
        path = folder / "made-of.json"
        said = path.read_text(encoding="utf-8")

        def refused(why, recordings=None):
            with self.assertRaisesRegex(Broken, why):
                run.mark(folder, self.cases, recordings or self.recordings, TABLE, ())

        (folder / "made-of 2.json").write_text(said, encoding="utf-8")
        refused("twice")
        (folder / "made-of 2.json").unlink()
        path.unlink()
        refused("does not say what it is made of")
        data = json.loads(said)
        for wrong in ("{", "[]", json.dumps({name: value for name, value in data.items() if name != "prompt"}), json.dumps(data | {"more": 1})):
            with self.subTest(said=wrong[:20]):
                path.write_text(wrong, encoding="utf-8")
                refused("cannot be read")
        path.write_text(json.dumps(data | {"model": "another"}), encoding="utf-8")
        refused("another model")
        path.write_text(said, encoding="utf-8")
        refused("another set", {id: world.recording(*REFUSED) for id in self.recordings})
        self.assertEqual(len(run.mark(folder, self.cases, self.recordings, TABLE, ())), 4)

    def test_39_a_set_is_not_played_with_money_that_is_only_in_memory(self):
        with self.assertRaises(Exception) as ended:
            run.play(lambda case, number: standins.DontKnow(), self.recordings, CAUSES, (), Ledger(10**9), self.folder / "runs", 1)
        # Said as what it is, not found out by something that falls over later.
        self.assertIsInstance(ended.exception, Broken)
        self.assertIn("in a file", str(ended.exception))

    def test_a_recording_that_cannot_be_shown_is_found_before_anything_is_paid(self):
        bad = world.recording(world.entry("F-badaaa", 1, "front", feed="bad-shop", status=200))
        self.recordings = self.recordings | {"c009": bad}
        model, money = self.counting(), self.money("fresh")
        with self.assertRaisesRegex(Broken, "cannot be shown"):
            run.play(lambda case, number: model, self.recordings, CAUSES, (), money, self.folder / "bad", 1)
        self.assertEqual((model.asked, money.spent), ([], 0))

    def report(self, name="runs"):
        with self.money(f"{name}.money") as money:
            return run.report(self.folder / name, self.cases, self.recordings, TABLE, (), money, 2)

    def test_the_report_has_the_baselines_beside_it(self):
        self.played(self.perfect)
        report = self.report()
        self.assertIn("### stand-in-perfect: 2 cases, 2 runs of each", report)
        self.assertIn('| always "I don\'t know" | 0 | 1 |', report)

    def test_the_report_shows_what_the_ledger_paid(self):
        self.played(self.perfect)
        with self.money("runs.money") as money:
            paid = money.spent
        report = self.report()
        self.assertIn(f"Runs asked of the model: 4. Runs in this report: 4. Paid from the ledger: {paid} millionths of a USD. These runs cost: {paid}.", report)
        self.assertNotIn("do not agree", report)

    def test_a_run_that_was_thrown_away_is_seen(self):
        for name, files, asked in (("both", ("c001-1.json", "c001-1.begun"), 5), ("one", ("c001-1.json",), 4)):
            with self.subTest(deleted=name):
                self.played(self.perfect, name=name)
                for file in files:
                    (self.folder / name / file).unlink()
                self.played(self.perfect, name=name)
                report = self.report(name)
                self.assertIn(f"Runs asked of the model: {asked}. Runs in this report: 4.", report)
                self.assertIn("**These do not agree:", report)
                self.assertLess(report.index("**These do not agree:"), report.index("### stand-in-perfect"))
                with self.money(f"{name}.money") as money:
                    self.assertIn(f"Paid from the ledger: {money.spent} millionths", report)

    def test_runs_that_were_asked_and_are_not_here_are_seen(self):
        self.played(self.perfect)
        with self.money("runs.money") as money:
            # Asked, and nothing paid.
            money.begin()
        self.assertIn("**These do not agree:", self.report())

    def test_the_report_is_of_the_ledger_that_paid(self):
        self.played(self.perfect)
        with self.money("fresh") as money, self.assertRaisesRegex(Broken, "another ledger"):
            run.report(self.folder / "runs", self.cases, self.recordings, TABLE, (), money, 2)

    def test_42_no_network_and_the_same_score(self):
        self.played(self.perfect)
        expected = self.report()
        done = subprocess.run(
            [sys.executable, "-B", "-c", GUARDED, str(self.folder), self.expected], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        found = json.loads(done.stdout)
        # The guard is seen to work, and then nothing knocks at it.
        self.assertEqual((found["control"], found["network"], found["truth_opened"]), (["socket.__new__"], [], []))
        self.assertEqual(found["report"], expected)
        # All that ran is of what is fingerprinted, but for the tests themselves.
        self.assertEqual(set(found["loaded"]) - {"tests"}, set(run.CODE))


# Plays, replays and reports in a process in which each socket and each other program is refused and written down.
GUARDED = """
import json, pathlib, sys

refused, opened = [], []


def guard(event, args):
    if event.startswith(("socket.", "subprocess.", "urllib.", "http.client.", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork")):
        refused.append(event)
        raise RuntimeError("no network here")
    if event == "open" and "/truth/" in str(args[0]):
        opened.append(str(args[0]))


sys.addaudithook(guard)
sys.path.insert(0, ".")
import socket

try:
    socket.socket()
except RuntimeError:
    pass
control, refused[:] = list(refused), []

from agent import standins
from agent.ledger import Ledger
from eval import run, sets
from tests import world

folder, expected = pathlib.Path(sys.argv[1]), sys.argv[2]
recordings = sets.recordings(folder / "set", expected)
run.play(lambda case, number: standins.DontKnow(), recordings, world.table().sentences, (), Ledger.create(folder / "guarded.money", 10**9), folder / "guarded", 2)
# Also while tools are used, which the one above does not.
run.play(lambda case, number: standins.NeverStops(), recordings, world.table().sentences, (), Ledger.create(folder / "used.money", 10**9), folder / "used", 1)
truth_opened = list(opened)
cases = sets.truths(folder / "set", expected)
# The runs that were saved outside, graded here again.
with Ledger.open(folder / "runs.money") as money:
    report = run.report(folder / "runs", cases, recordings, world.table(), (), money, 2)
here = pathlib.Path.cwd()
files = {pathlib.Path(one.__file__).resolve() for one in list(sys.modules.values()) if getattr(one, "__file__", None)}
loaded = sorted({one.relative_to(here).parts[0] for one in files if one.is_relative_to(here)})
print(json.dumps({"control": control, "network": refused, "truth_opened": truth_opened, "report": report, "loaded": loaded}))
"""


class Sets(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = pathlib.Path(temporary.name)

    def test_a_case_has_a_number_and_no_other_name(self):
        expected = write_set(self.folder, {"ended-after": (world.ENDED, "ended-after")})
        for read in (sets.recordings, sets.truths):
            with self.assertRaisesRegex(Broken, "no other name"):
                read(self.folder, expected)

    def test_a_set_that_has_changed(self):
        expected = write_set(self.folder)
        (self.folder / "truth" / "c002.json").write_text('{"kind": "failure", "truth": "ended-after"}', encoding="utf-8")
        with self.assertRaisesRegex(Broken, "truth has changed"):
            sets.truths(self.folder, expected)
        path = self.folder / "cases.json"
        path.write_text(json.dumps({"cases": json.loads(path.read_text(encoding="utf-8"))["cases"][:1]}), encoding="utf-8")
        with self.assertRaisesRegex(Broken, "cases.json has changed"):
            sets.recordings(self.folder, expected)

    def test_only_failures_for_now(self):
        expected = write_set(self.folder, kind="question")
        with self.assertRaisesRegex(Broken, "not yet for values"):
            sets.truths(self.folder, expected)
