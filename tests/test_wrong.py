"""The list of mistakes (wrong.py) is a check as well: a mistake that nobody notices has to make it red. Here it runs for real, on
something small, with another list in the place of its own."""

import contextlib
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from tests import wrong

WRONG = (pathlib.Path(__file__).resolve().parent / "wrong.py").read_text(encoding="utf-8")
LIST = '''
def mistakes():
    return [Wrong(name, "x", "grader/small.py", test, ((old, new),)) for name, test, old, new in {}]


def copy_to(folder):
    for name in ("grader", "tests"):
        shutil.copytree(ROOT / name, folder / name)


'''
SMALL = "def one():\n    return 1\n\n\ndef two():\n    return 2\n"
TEST = "import unittest\n\nfrom grader import small\n\n\nclass Small(unittest.TestCase):\n"
ONE = "    def test_one(self):\n        self.assertEqual(small.one(), 1)\n\n"
TWO = "    def test_two(self):\n        self.assertEqual(small.two(), 2)\n"
# It comes first, and it is all right.
MORE = "import unittest\n\n\nclass More(unittest.TestCase):\n    def test_one(self):\n        pass\n"
NOTICED = [("one.other", "test_one", "return 1", "return 3"), ("two.other", "test_two", "return 2", "return 3")]


class Wrong(unittest.TestCase):
    def go(self, *words, mistakes=NOTICED, tests=ONE + TWO, jobs="1", first=""):
        with tempfile.TemporaryDirectory() as name:
            folder = pathlib.Path(name)
            for file, text in {
                "grader/__init__.py": "", "grader/small.py": SMALL, "tests/__init__.py": first, "tests/test_small.py": TEST + tests, "tests/test_more.py": MORE,
                "tests/wrong.py": WRONG.replace("\nif __name__ ==", LIST.format(mistakes) + "\nif __name__ =="),
            }.items():
                (folder / file).parent.mkdir(exist_ok=True)
                (folder / file).write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-I", "-B", "tests/wrong.py", *words], cwd=folder, capture_output=True, text=True, timeout=60, env={"PATH": os.environ["PATH"], "JOBS": jobs})
            return done.returncode, done.stdout + done.stderr

    def red(self, words, *asked, **more):
        with self.subTest(words):
            ended, said = self.go(*asked, **more)
            self.assertEqual((ended, words in said), (1, True), said)

    def test_mistakes_that_are_noticed_are_green(self):
        ended, said = self.go()
        self.assertEqual((ended, said), (0, "The unchanged copy passes: 3 tests.\n2 of 2 mistakes, 0 of them not noticed as they should be, 0 noticed by a message only: none.\n"))

    def test_a_mistake_that_nobody_notices_is_red(self):
        one, two = NOTICED
        same = ("two.same", "test_two", "return 2", "return 1 + 1")
        self.red("two.same: test_two did not notice it. Others that did: []", mistakes=[one, same])
        # Also as the last of several, and if several are tried at once.
        self.red("3 of 3 mistakes, 1 of them not noticed", mistakes=[one, two, same])
        self.red("3 of 3 mistakes, 1 of them not noticed", mistakes=[one, two, same], jobs="2")
        self.red("one.more: test_two did not notice it. Others that did: ['test_one']", mistakes=[one, ("one.more", "test_two", "return 1", "return 4")])
        for why, nothing in {"NameError": "nothing", "ModuleNotFoundError": "__import__('nothing')", "SyntaxError": "eval('(')", "AttributeError": "(2).nothing", "TypeError": "len(2)"}.items():
            self.red(f"two.nothing: test_two broke: {why}", mistakes=[one, ("two.nothing", "test_two", "return 2", f"return {nothing}")])
        self.red("two.nowhere: not valid: stands 0 times", mistakes=[one, ("two.nowhere", "test_two", "return 7", "return 8")])
        self.red("two.twice: not valid: stands 2 times", mistakes=[one, ("two.twice", "test_two", "    return", "    return 1 +")])
        # What was put in before is out again, and cannot be noticed in its place.
        self.red("one.same: test_one did not notice it. Others that did: []", mistakes=[one, two, ("one.same", "test_one", "def two():", "def two(more=0):")])

    def test_what_proves_nothing_is_red(self):
        one, two = NOTICED
        self.red("The unchanged copy does not pass", tests=ONE.replace("1)", "9)") + TWO.replace("2)", "9)"))
        # Nobody can end it all in the first line that is read.
        self.red("the tests did not run", first="import os\n\nos._exit(0)\n")
        # A test that cannot be found by its name is not run.
        self.red("The unchanged copy does not pass", tests=ONE + TWO + "    test_two = None\n")
        self.red("Tests that are not there: ['test_two']", tests=ONE)
        self.red("tests that no mistake names: ['test_two']", mistakes=[one])
        self.red("two mistakes with the same name: ['one.other']", mistakes=[one, two, one])
        self.red("not known: one.othr", "one.othr")

    def test_a_test_that_fails_by_itself_is_not_believed_by_itself(self):
        # The second test needs what the first one leaves behind.
        first = "    def test_one(self):\n        small.seen = 1\n        self.assertEqual(small.one(), 1)\n\n"
        second = "    def test_two(self):\n        self.assertEqual((small.two(), getattr(small, \"seen\", 0)), (2, 1))\n"
        one, _ = NOTICED
        self.red("two.same: test_two did not notice it", tests=first + second, mistakes=[one, ("two.same", "test_two", "return 2", "return 1 + 1")])

    def test_all_parts_together_are_all_of_them(self):
        missed = ("two.same", "test_two", "return 2", "return 1 + 1")
        for mistakes, red in (([missed, NOTICED[0]], "1/2"), ([NOTICED[0], missed], "2/2")):
            for part in ("1/2", "2/2"):
                ended, said = self.go(part, mistakes=mistakes)
                self.assertEqual((ended, f"1 of 2 mistakes, {int(part == red)} of them not noticed" in said), (int(part == red), True), said)
        many = [types.SimpleNamespace(name=f"number {number}") for number in range(1000)]
        self.assertEqual(wrong.chosen([], many), many)
        for of in (1, 2, 4, 9):
            parts = [one.name for number in range(1, of + 1) for one in wrong.chosen([f"{number}/{of}"], many)]
            self.assertEqual(sorted(parts), sorted(one.name for one in many))


class Many(unittest.TestCase):
    """Here nothing is put in and no test runs, so there can be a thousand."""

    def test_none_of_them_is_lost(self):
        # Whoever takes one out or adds one says so here. Those that take a line of the table out are counted in test_table.py.
        self.assertEqual(sum(not one.name.startswith("needs.") for one in wrong.mistakes()), 810)

    def test_one_of_many_is_enough_wherever_it_stands(self):
        many = [wrong.Wrong(f"number {number}", "x", "x", "test_x", ()) for number in range(1000)]
        for jobs in (1, 4):
            for missed in (0, 1, 2, 3, 99, 100, 500, 998, 999):
                together, busy, shared = threading.Barrier(jobs, timeout=20), set(), []

                def look(one, folder):
                    shared.extend([folder] if folder in busy else [])
                    busy.add(folder)
                    # So many are tried at once, each in a folder of its own.
                    together.wait()
                    busy.discard(folder)
                    return ("nobody noticed it" if one is many[missed] else ""), ""

                with mock.patch.multiple(wrong, mistakes=lambda: many, TESTS={"test_x": ["test_x"]}, copy_to=lambda folder: None, run_in=lambda folder, test=None, only=False: {"run": 1, "failed": {}, "broken": {}}, look=look), \
                        mock.patch.dict(os.environ, {"JOBS": str(jobs), "GITHUB_STEP_SUMMARY": ""}), contextlib.redirect_stdout(io.StringIO()) as out, self.subTest(jobs=jobs, missed=missed):
                    ended = wrong.main([])
                    self.assertEqual((ended, "1000 of 1000 mistakes, 1 of them not noticed" in out.getvalue(), shared), (1, True, []))

    def test_the_named_test_runs_first_and_by_itself(self):
        saw, nothing, broke = ({"run": 1, "failed": failed, "broken": broken} for failed, broken in (
            ({"tests.x.X.test_x": ["saw it"]}, {}), ({}, {}), ({"tests.x.X.test_x": ["a part"]}, {"tests.x.X.test_x": "NameError"})))
        with tempfile.TemporaryDirectory() as name:
            folder = pathlib.Path(name)
            (folder / "x").write_text("old")
            for passes, found, asked in (
                    (True, [saw], [True]), (True, [nothing, saw], [True, False]), (True, [broke, saw], [True, False]), (False, [saw], [False])):
                with self.subTest(asked=asked, passes=passes), mock.patch.object(wrong, "BY_ITSELF", {"test_x"} if passes else set()), \
                        mock.patch.object(wrong, "run_in", side_effect=found) as run_in:
                    self.assertEqual(wrong.look(wrong.Wrong("x", "x", "x", "test_x", (("old", "new"),)), folder), ("", "saw it"))
                    self.assertEqual([bool(call.kwargs.get("only")) for call in run_in.call_args_list], asked)

    def test_by_itself_runs_no_other(self):
        with tempfile.TemporaryDirectory() as name:
            folder = pathlib.Path(name)
            (folder / "tests").mkdir()
            (folder / "tests" / "__init__.py").write_text("")
            (folder / "tests" / "test_small.py").write_text(
                "import unittest\n\n\nclass Small(unittest.TestCase):\n    def test_one(self):\n        pass\n\n    def test_one_more(self):\n        pass\n")
            with mock.patch.object(wrong, "TESTS", {"test_small": ["test_one", "test_one_more"]}):
                self.assertEqual([wrong.run_in(folder, "test_one", only=only)["run"] for only in (True, False)], [1, 2])

    def test_what_takes_too_long_is_not_noticed(self):
        with tempfile.TemporaryDirectory() as name:
            folder = pathlib.Path(name)
            (folder / "x").write_text("old")
            with mock.patch.object(wrong, "run_in", side_effect=subprocess.TimeoutExpired("x", 120)), self.assertRaises(subprocess.TimeoutExpired):
                wrong.look(wrong.Wrong("x", "x", "x", "test_x", (("old", "new"),)), folder)
            # And it is out again.
            self.assertEqual((folder / "x").read_text(), "old")
