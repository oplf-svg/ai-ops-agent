"""What the full run asks of the smoke test and the practice before it starts. No model is asked."""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

from agent import ledger, standins
from eval import gates, run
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


class Gates(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        self.money = ledger.Ledger.create(self.folder / "ledger", 10_000_000)
        self.addCleanup(self.money.close)
        self.cached = standins.Cached(Reads())
        self.smoke, self.practice, self.saved = (self.folder / name for name in ("smoke", "practice", "scored"))
        for record, case in ((self.smoke, "s1"), (self.practice, "p1")):
            self.play(record, case)

    def play(self, folder, case, model=None, money=None):
        run.play(lambda *_: model or self.cached, {case: world.recording()}, CAUSES, world.RUNBOOKS, money or self.money, folder, runs=1)

    def full(self, model=None, runs=2):
        run.full(
            lambda *_: model or self.cached, {"c1": world.recording()}, CAUSES, world.RUNBOOKS, self.money, self.saved, self.smoke,
            self.practice, runs)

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

    def test_39_with_all_shown_the_full_run_is_played(self):
        self.full()
        self.assertEqual(len(list(self.saved.glob("c1-*.json"))), 2)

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
                self.refused(f"a run of the {name} read only 49% of its prompt tokens")
                self.change(folder, read=50_000)
                gates._read_enough(gates._record(folder, name, self.now(), self.money), name)
                next(folder.glob("?1-1.json")).write_text(text, encoding="utf-8")

    def now(self):
        return json.loads((self.smoke / "made-of.json").read_text(encoding="utf-8"))

    def test_39_a_smoke_test_without_a_cache(self):
        self.smoke = self.folder / "uncached"
        self.play(self.smoke, "s2", model=Reads())
        self.refused("smoke test read only 0%")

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

    def test_39_the_dearest_of_several_runs_counts(self):
        for folder, case, most in ((self.smoke, "s2", gates.MOST_BY_SMOKE // gates.PLANNED), (self.practice, "p2", gates.MOST_PROJECTED // 2)):
            with self.subTest(case=case):
                path = folder / f"{case[0]}1-1.json"
                cheap = path.read_text(encoding="utf-8")
                (folder / f"{case}-1.json").write_text(json.dumps(json.loads(cheap) | {"cost": most + 1}), encoding="utf-8")
                self.refused("USD")
                (folder / f"{case}-1.json").unlink()

    def test_39_what_would_be_paid_at_the_end(self):
        # Two runs are left, at the price of the dearest run of the practice, on top of what was paid.
        room = gates.MOST_PROJECTED - self.money.spent
        self.change(self.practice, cost=room // 2 + 1)
        self.refused("with the 2 runs that are left")
        self.change(self.practice, cost=room // 2)
        self.full()

    def test_39_only_the_runs_that_are_left_are_projected(self):
        self.full(runs=1)
        self.change(self.practice, cost=gates.MOST_PROJECTED - self.money.spent)
        self.full(runs=2)

    def test_39_the_process_ends_and_says_why_in_one_sentence(self):
        code = (
            "import pathlib, sys; from eval import gates; "
            "gates.check({}, None, pathlib.Path(sys.argv[1]) / 'none', pathlib.Path(sys.argv[1]), 1); print('went on')")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(self.folder)], cwd=run.ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr), (1, "", "The full run does not start: there is no record of the smoke test that can be read.\n"))
