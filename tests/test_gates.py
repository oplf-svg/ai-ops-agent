"""What the full run asks of the smoke test and the practice before it starts. No model is asked."""

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from agent import ledger, standins
from eval import gates, run
from eval.twins import published
from grader.grade import Case
from grader import Broken
from tests import world

CAUSES = {code: "Made up." for code in world.table().causes}


class Reads:
    """Asks for much in each of some replies, so that the history is far longer than the prompt, and then does not know."""

    name = "stand-in-reads"

    def __init__(self, turns=5):
        self._turns = turns

    def create(self, request):
        if standins._turn(request) < self._turns:
            return standins._asks(request, *([("get_row", {"table": "orders", "where": []})] * 15))
        return standins.DontKnow().create(request)


class Dies:
    """The same model, until the process is stopped in the middle of a run."""

    def __init__(self, model):
        self.name, self._model, self._left = model.name, model, 2

    def create(self, request):
        self._left -= 1
        if self._left < 0:
            raise KeyboardInterrupt
        return self._model.create(request)


class Gates(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        self.money = ledger.Ledger.create(self.folder / "ledger", 10_000_000)
        self.addCleanup(self.money.close)
        self.cached = standins.Cached(Reads())
        self.smoke, self.practice, self.saved = (self.folder / name for name in ("smoke", "practice", "scored"))
        # A second scored set, not begun.
        self.twins = self.folder / "twins"
        for record, case in ((self.smoke, "s1"), (self.practice, "p1")):
            self.play(record, case)

    def play(self, folder, case, model=None, money=None):
        run.play(lambda *_: model or self.cached, {case: world.recording()}, CAUSES, world.RUNBOOKS, money or self.money, folder, runs=1)

    def book(self):
        """Makes the ledger agree with the records, after a test has changed them."""
        paths = [
            path for path in self.folder.glob("*/*.json") if path.name != "made-of.json"
            and json.loads((path.parent / "made-of.json").read_text(encoding="utf-8"))["ledger"] == self.money.id]
        self.money._set(1000 * sum(json.loads(path.read_text(encoding="utf-8"))["cost"] for path in paths), "", len(paths))

    def practise(self, superseded=(), model=None):
        run.practise(
            lambda *_: model or self.cached, {"p1": world.recording()}, CAUSES, world.RUNBOOKS, self.money, self.practice, self.smoke,
            superseded, runs=2)

    def full(self, model=None, runs=2, saved=None, case="c1", scored=None, superseded=()):
        saved = saved or self.saved
        run.full(
            lambda *_: model or self.cached, {case: world.recording()}, CAUSES, world.RUNBOOKS, self.money, saved, self.smoke,
            self.practice, [self.saved, self.twins] if scored is None else scored, runs, superseded)

    def refused(self, why, **more):
        asked = self.money.asked
        with self.assertRaisesRegex(gates.Refused, why):
            self.full(**more)
        # Nothing was asked of the model.
        self.assertEqual((self.money.asked, self.saved.exists()), (asked, False))

    def change(self, folder, **values):
        (path,) = (path for path in folder.glob("*.json") if path.name != "made-of.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        data["tokens"] |= {name: value for name, value in values.items() if name != "cost"}
        data["cost"] = values.get("cost", data["cost"])
        path.write_text(json.dumps(data), encoding="utf-8")
        self.book()

    def test_39_with_all_shown_the_full_run_is_played(self):
        self.full()
        self.assertEqual(len(list(self.saved.glob("c1-*.json"))), 2)

    def test_39_with_all_shown_the_full_run_is_played_again(self):
        # With all runs of the set made, none is missing, also when only they are left of all scored runs.
        self.full(runs=2)
        self.twins.mkdir()
        self.twins.joinpath("made-of.json").write_text((self.saved / "made-of.json").read_text(encoding="utf-8"), encoding="utf-8")
        one = (self.saved / "c1-1.json").read_text(encoding="utf-8")
        for number in range(1, gates.SCORED - 1):
            (self.twins / f"t{number}-1.json").write_text(one, encoding="utf-8")
        self.book()
        self.full(runs=2)

    def test_39_the_first_request_of_a_run_is_counted(self):
        data = json.loads((self.smoke / "s1-1.json").read_text(encoding="utf-8"))
        first = self.cached.reports[0]
        self.assertEqual(data["tokens"]["first"], first["input_tokens"] + first["cache_creation_input_tokens"] + first["cache_read_input_tokens"])

    def test_39_without_a_record_it_does_not_start(self):
        for record, name in ((self.smoke, "smoke test"), (self.practice, "practice")):
            with self.subTest(name=name):
                record.rename(self.folder / "away")
                self.refused(f"no record of the {name}")
                record.mkdir()
                self.refused(f"no record of the {name}")
                record.rmdir()
                (self.folder / "away").rename(record)

    def test_39_a_record_without_a_run_or_that_cannot_be_read(self):
        path = self.smoke / "s1-1.json"
        text = path.read_text(encoding="utf-8")
        path.unlink()
        self.refused("has no run")
        for wrong in ("{", "[]", json.dumps({**json.loads(text), "cost": -1}), json.dumps({**json.loads(text), "model_asked": "another"}),
                      json.dumps({**json.loads(text), "tokens": {"prompt": 1, "read": 1}})):
            with self.subTest(wrong=wrong[:40]):
                path.write_text(wrong, encoding="utf-8")
                self.refused("no record of the smoke test that can be read")

    def test_39_a_record_of_another_model_prompt_or_code(self):
        for folder, name in ((self.smoke, "smoke test"), (self.practice, "practice")):
            path = folder / "made-of.json"
            text = path.read_text(encoding="utf-8")
            # Written out, so that none is taken from the list without being seen.
            for key in ("model", "prompt", "tools", "causes", "told", "effort", "limits", "code"):
                with self.subTest(name=name, key=key):
                    made = json.loads(text)
                    made[key] = {} if key == "limits" else "another"
                    if key == "model":
                        run_file = next(folder.glob("?1-1.json"))
                        saved = run_file.read_text(encoding="utf-8")
                        run_file.write_text(json.dumps(json.loads(saved) | {"model_asked": "another"}), encoding="utf-8")
                    path.write_text(json.dumps(made), encoding="utf-8")
                    self.refused(f"the {name} was made with another {key}")
                    path.write_text(text, encoding="utf-8")
                    if key == "model":
                        run_file.write_text(saved, encoding="utf-8")

    def test_39_a_record_paid_from_another_ledger(self):
        with ledger.Ledger.create(self.folder / "other", 10_000_000) as other:
            self.play(self.folder / "elsewhere", "s2", money=other)
        self.smoke = self.folder / "elsewhere"
        self.refused("paid from another ledger")

    def test_39_too_little_read_from_the_cache(self):
        for folder, name in ((self.smoke, "smoke test"), (self.practice, "practice")):
            with self.subTest(name=name):
                text = next(folder.glob("?1-1.json")).read_text(encoding="utf-8")
                self.change(folder, prompt=100_000, read=49_999, first=1_000)
                self.refused(f"the runs of the {name} that can tell read only 49% of their prompt tokens")
                self.change(folder, read=50_000)
                gates._read_enough(gates._record(folder, name, self.now(), self.money), name)
                next(folder.glob("?1-1.json")).write_text(text, encoding="utf-8")

    def now(self):
        return json.loads((self.smoke / "made-of.json").read_text(encoding="utf-8"))

    def test_39_a_smoke_test_without_a_cache(self):
        old, self.smoke = self.smoke, self.folder / "uncached"
        self.play(self.smoke, "s2", model=Reads())
        self.refused("smoke test that can tell read only 0%", superseded=[old])
        # Only the prompt with the causes and tools is read: six replies, each reading as much as the first request has.
        self.change(self.smoke, prompt=100_000, first=5_000, read=30_000)
        self.refused("smoke test that can tell read only 30%")

    def test_39_a_run_that_cannot_tell_does_not_count(self):
        # Six replies, and the first request is a fifteenth of all: the prompt alone would be 40% of it.
        self.change(self.smoke, prompt=15_000, first=1_000, read=15_000)
        self.refused("long enough")
        self.change(self.smoke, prompt=15_001)
        self.full()

    def test_39_a_first_request_without_a_count(self):
        self.change(self.smoke, first=0)
        self.refused("no count for its first request")

    def test_39_the_dearest_smoke_run_times_all_runs(self):
        self.change(self.smoke, cost=gates.MOST_BY_SMOKE // gates.PLANNED + 1)
        self.refused("459 runs cost 8.00 USD, more than 8.00")
        self.change(self.smoke, cost=gates.MOST_BY_SMOKE // gates.PLANNED)
        self.full()

    def room(self):
        """What the cap on the projection leaves beside all that was paid but for the run of the practice."""
        return gates.MOST_PROJECTED - self.money.spent + json.loads((self.practice / "p1-1.json").read_text(encoding="utf-8"))["cost"]

    def also(self, folder, case, **values):
        """One more run in a record, made of the one that is there."""
        data = json.loads((folder / f"{case[0]}1-1.json").read_text(encoding="utf-8"))
        data["tokens"] |= {name: value for name, value in values.items() if name not in ("cost", "replies")}
        data["cost"] = values.get("cost", data["cost"])
        if "replies" in values:
            data["models_said"] = data["models_said"][:values["replies"]]
        (folder / f"{case}-1.json").write_text(json.dumps(data), encoding="utf-8")
        self.book()

    def test_39_the_runs_that_can_tell_are_counted_together(self):
        # A run of three requests can read a third although the history is read. Beside others that read more it does not stop.
        self.change(self.practice, prompt=44_000, first=2_000, read=35_000)
        self.also(self.practice, "p2", prompt=44_000, first=4_000, read=14_000, replies=3)
        self.full()

    def test_39_a_run_that_cannot_tell_does_not_lift_the_others(self):
        self.change(self.practice, prompt=100_000, first=1_000, read=49_000)
        self.also(self.practice, "p2", prompt=100_000, first=20_000, read=100_000)
        self.refused("practice that can tell read only 49%")

    def test_39_what_would_be_paid_at_the_end(self):
        # All scored runs are left, also those of the sets that are not begun, at the price of the dearest run of the practice, which
        # is paid already and once more.
        room = self.room()
        self.change(self.practice, cost=room // (gates.SCORED + 1) + 1)
        self.refused("with the 360 scored runs that are left")
        self.change(self.practice, cost=room // (gates.SCORED + 1))
        self.full()

    def test_39_runs_made_in_any_scored_set_are_not_projected(self):
        self.full(saved=self.twins, case="t1")
        room = self.room()
        self.change(self.practice, cost=room // (gates.SCORED - 1) + 1)
        self.refused("with the 358 scored runs that are left", scored=[self.saved, self.twins, self.twins])
        self.change(self.practice, cost=room // (gates.SCORED - 1))
        # The same folder named twice is one folder.
        self.full(scored=[self.saved, self.twins, self.folder / "." / "twins"])

    def test_39_the_folders_of_the_scored_runs(self):
        self.refused("not among those of the scored runs", scored=[self.twins])
        self.refused("is counted as a scored run", scored=[self.saved, self.practice])
        self.refused("this set has 361 runs to make", runs=361)
        # What stands in a folder of scored runs has to be runs of the same kind.
        self.twins.mkdir()
        (self.twins / "t1-1.json").write_text("{}", encoding="utf-8")
        self.refused("no record of the scored runs that can be read")

    def test_39_the_dearest_of_several_runs_counts(self):
        for folder, case, most in ((self.smoke, "s2", gates.MOST_BY_SMOKE // gates.PLANNED), (self.practice, "p2", gates.MOST_PROJECTED // gates.SCORED)):
            with self.subTest(case=case):
                self.also(folder, case, cost=most + 1)
                self.refused("USD")
                (folder / f"{case}-1.json").unlink()
                self.book()

    def test_39_a_paid_run_that_is_in_no_record(self):
        # A dear run of the smoke test is taken away.
        self.also(self.smoke, "s2", cost=1_000_000)
        (self.smoke / "s2-1.json").unlink()
        self.refused("the ledger counts 3 runs")
        self.book()
        # A run that was begun and never saved: counted, and nothing paid.
        self.money.begin()
        (self.smoke / "s3-1.begun").write_text(json.dumps({"spent": self.money.spent}), encoding="utf-8")
        self.refused("the ledger counts 3 runs")
        self.book()
        # As many runs, and less or more money.
        for paid in (self.money.spent - 1, self.money.spent + 1):
            self.money._set(1000 * paid, "", 2)
            self.refused(f"counts 2 runs and {paid} millionths")

    def test_39_records_that_were_made_anew_are_counted(self):
        old = self.smoke
        self.smoke = self.folder / "again"
        self.play(self.smoke, "s2")
        self.refused("the ledger counts 3 runs")
        # Of other code by now, which does not matter for what was paid. Named twice, and counted once.
        made = json.loads((old / "made-of.json").read_text(encoding="utf-8"))
        (old / "made-of.json").write_text(json.dumps(made | {"code": "another"}), encoding="utf-8")
        self.full(superseded=[old, old, self.smoke])

    def test_39_one_folder_is_not_both_the_smoke_test_and_the_practice(self):
        (self.folder / "link").symlink_to(self.smoke)
        for other in (self.smoke, self.practice / ".." / "smoke", self.folder / "link"):
            with self.subTest(other=other.name):
                practice, self.practice = self.practice, other
                # The runs of the practice are named as well, so that all that was paid is there.
                self.refused("are one folder", superseded=[practice])
                self.practice = practice

    def test_39_the_practice_starts_only_after_a_good_smoke_test(self):
        # The folder of the practice of the other tests holds a run already, and is counted with what was paid.
        self.practise()
        self.assertEqual(len(list(self.practice.glob("p1-*.json"))), 2)
        asked = self.money.asked
        self.practice = self.folder / "second"
        self.refused_practice("the ledger counts")
        superseded = [self.folder / "practice"]
        self.change(self.smoke, cost=gates.MOST_BY_SMOKE // gates.PLANNED + 1)
        self.refused_practice("459 runs cost", superseded)
        self.change(self.smoke, cost=1, prompt=100_000, first=1_000, read=49_000)
        self.refused_practice("smoke test that can tell read only 49%", superseded)
        self.change(self.smoke, read=100_000)
        self.practise(superseded)
        self.assertEqual(self.money.asked, asked + 2)

    def refused_practice(self, why, superseded=()):
        asked = self.money.asked
        with self.assertRaisesRegex(gates.Refused, why):
            self.practise(superseded)
        self.assertEqual(self.money.asked, asked)

    def test_39_an_interrupted_scored_run_is_saved_and_the_full_run_goes_on(self):
        with self.assertRaises(KeyboardInterrupt):
            self.full(model=Dies(self.cached))
        self.assertTrue((self.saved / "c1-1.begun").exists() and not (self.saved / "c1-1.json").exists())
        self.full()
        self.assertEqual(json.loads((self.saved / "c1-1.json").read_text(encoding="utf-8"))["stop_reason"], "error")
        self.assertTrue((self.saved / "c1-2.json").exists())

    def test_39_an_interrupted_practice_run_is_saved_and_the_practice_goes_on(self):
        with self.assertRaises(KeyboardInterrupt):
            self.practise(model=Dies(self.cached))
        self.practise()
        self.assertEqual(json.loads((self.practice / "p1-2.json").read_text(encoding="utf-8"))["stop_reason"], "error")

    def test_39_a_dear_interrupted_run_is_in_the_projection(self):
        with self.assertRaises(KeyboardInterrupt):
            self.full(model=Dies(self.cached))
        # As if the run had cost so much that all scored runs no longer fit, by one millionth.
        practice = json.loads((self.practice / "p1-1.json").read_text(encoding="utf-8"))["cost"]
        self.money._set(1000 * (gates.MOST_PROJECTED - practice * (gates.SCORED - 1) + 1), "")
        asked = self.money.asked
        with self.assertRaisesRegex(gates.Refused, "with the 359 scored runs that are left"):
            self.full()
        self.assertEqual((self.money.asked, (self.saved / "c1-2.json").exists()), (asked, False))

    def test_39_a_stopped_set_is_not_saved_over(self):
        with self.assertRaises(KeyboardInterrupt):
            self.full(model=Dies(self.cached))
        (self.saved / "c1-1.begun").write_text(json.dumps({"stop": "another model replied"}), encoding="utf-8")
        with self.assertRaises((Broken, gates.Refused)) as raised:
            self.full()
        # Stopped before the gate, which would refuse for another reason.
        self.assertEqual(str(raised.exception), "another model replied")
        self.assertFalse((self.saved / "c1-1.json").exists())

    def test_39_a_cut_off_run_is_saved_after_the_code_has_changed(self):
        with self.assertRaises(KeyboardInterrupt):
            self.full(model=Dies(self.cached))
        path = self.saved / "made-of.json"
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"code": "another"}), encoding="utf-8")
        # The folder of the old code is no scored set any more.
        self.full(saved=self.twins, case="t1", scored=[self.twins], superseded=[self.saved])
        self.assertTrue((self.saved / "c1-1.json").exists() and (self.twins / "t1-1.json").exists())

    def test_39_a_run_that_the_ledger_did_not_count_is_played_again(self):
        # Cut off after the note that a run is begun, and before the ledger counted it.
        with mock.patch.object(self.money, "begin", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.full()
        self.assertTrue((self.saved / "c1-1.begun").exists())
        self.full()
        self.assertNotEqual(json.loads((self.saved / "c1-1.json").read_text(encoding="utf-8"))["stop_reason"], "error")

    def test_39_an_uncounted_run_of_another_set_is_seen_before_more_is_paid(self):
        with mock.patch.object(self.money, "begin", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.full(saved=self.twins, case="t1")
        self.full()
        self.full(saved=self.twins, case="t1")
        self.assertNotEqual(json.loads((self.twins / "t1-1.json").read_text(encoding="utf-8"))["stop_reason"], "error")

    def test_39_a_cut_off_run_of_another_scored_set_is_saved_before_the_gate(self):
        with self.assertRaises(KeyboardInterrupt):
            self.full(model=Dies(self.cached), saved=self.twins, case="t1")
        self.full()
        self.assertTrue((self.twins / "t1-1.json").exists())

    def test_39_nothing_is_saved_into_the_runs_of_another_ledger(self):
        with self.assertRaises(KeyboardInterrupt):
            self.full(model=Dies(self.cached))
        path = self.saved / "made-of.json"
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"ledger": "another"}), encoding="utf-8")
        with self.assertRaises((Broken, gates.Refused)):
            self.full()
        self.assertFalse((self.saved / "c1-1.json").exists())

    def test_39_a_lower_cap_lowers_what_may_be_projected(self):
        # What is paid by the smoke test and the practice, and all scored runs at the price of the practice run. That and half a dollar
        # has to fit under the cap.
        least = self.money.spent + json.loads((self.practice / "p1-1.json").read_text(encoding="utf-8"))["cost"] * gates.SCORED + 500_000
        for cap, passes in ((least - 1, False), (least, True)):
            with self.subTest(cap=cap):
                shutil.rmtree(self.smoke)
                shutil.rmtree(self.practice)
                self.money = ledger.Ledger.create(self.folder / f"low-{cap}", cap)
                self.addCleanup(self.money.close)
                # A new cache, so that the runs cost what they cost before.
                self.cached = standins.Cached(Reads())
                self.play(self.smoke, "s1")
                self.play(self.practice, "p1")
                if passes:
                    self.full()
                else:
                    self.refused(f"more than {(cap - 500_000) / 1_000_000:.2f}")

    def test_39_the_twins_and_controls_go_through_the_same_gate(self):
        twins, controls = published({"c001": world.recording()}, [Case("c001", "failure", "ended-after")])
        folders = [self.saved, self.twins, self.folder / "controls"]
        for recordings, folder in ((twins, folders[1]), (controls, folders[2])):
            run.full(
                lambda *_: self.cached, recordings, CAUSES, world.RUNBOOKS, self.money, folder, self.smoke, self.practice, folders, 2)
        self.assertEqual(sorted(path.name for path in folders[1].glob("*.json")), ["made-of.json", "t001-1.json", "t001-2.json"])
        # Their four runs are among the scored ones: as many fewer are left to project.
        self.assertEqual(gates._left(self.now(), self.money, self.saved, folders, 0), gates.SCORED - 4)

    def test_39_a_run_that_was_not_counted_is_forgotten_before_another_set_pays(self):
        with mock.patch.object(self.money, "begin", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.play(self.folder / "one", "s2")
        self.play(self.folder / "other", "s3")
        self.play(self.folder / "one", "s2")
        self.assertNotEqual(json.loads((self.folder / "one" / "s2-1.json").read_text(encoding="utf-8"))["stop_reason"], "error")
        self.agrees()

    def test_39_a_run_that_was_cut_off_is_saved_before_another_set_pays(self):
        with self.assertRaises(KeyboardInterrupt):
            self.play(self.folder / "one", "s2", model=Dies(self.cached))
        self.play(self.folder / "other", "s3")
        self.assertEqual(json.loads((self.folder / "one" / "s2-1.json").read_text(encoding="utf-8"))["stop_reason"], "error")
        self.agrees()

    def test_39_a_stopped_set_does_not_stop_another_one_here(self):
        with self.assertRaises(KeyboardInterrupt):
            self.play(self.folder / "one", "s2", model=Dies(self.cached))
        begun = self.folder / "one" / "s2-1.begun"
        begun.write_text(json.dumps(json.loads(begun.read_text(encoding="utf-8")) | {"stop": "another model replied"}), encoding="utf-8")
        self.play(self.folder / "other", "s3")
        # Its run stays as it is, so what it cost stands in no run, and no gate passes that.
        self.assertFalse((self.folder / "one" / "s2-1.json").exists())
        with self.assertRaisesRegex(gates.Refused, "ledger"):
            gates._all_paid(self.money, [self.folder / "one", self.folder / "other"])

    def test_39_a_folder_that_is_gone_is_not_passed_over(self):
        with self.assertRaises(KeyboardInterrupt):
            self.play(self.folder / "one", "s2", model=Dies(self.cached))
        (self.folder / "one").rename(self.folder / "moved")
        self.play(self.folder / "other", "s3")
        with self.assertRaisesRegex(gates.Refused, "ledger"):
            gates._all_paid(self.money, [self.folder / "moved", self.folder / "other"])

    def agrees(self):
        """All that the ledger counts and paid stands in the folders, and nothing more."""
        runs = [json.loads(path.read_text(encoding="utf-8")) for path in self.folder.glob("*/*.json") if path.name != "made-of.json"]
        self.assertEqual((len(runs), sum(one["cost"] for one in runs)), (self.money.asked, self.money.spent))

    def test_39_the_process_ends_and_says_why_in_one_sentence(self):
        code = (
            "import pathlib, sys; from eval import gates; "
            "folder = pathlib.Path(sys.argv[1]); gates.check({}, None, folder / 'none', folder, folder, [folder], 1, []); print('went on')")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(self.folder)], cwd=run.ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr), (1, "", "The run does not start: there is no record of the smoke test that can be read.\n"))
