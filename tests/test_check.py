"""Row 19 of docs/contract.md: the table of causes is tried on each recording that was just made."""

import contextlib
import io
import itertools
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from grader import Broken
from recorder import check
from recorder.plan import chosen
from tests import world
from tests.test_table import ROOT, STORIES, Gap, recording

# Two whose cause has its lines, one whose cause has none yet, and one that nobody can know.
TOLD = {
    "mark-before-effect": STORIES["mark-before-effect"][0], "trouble-counted": STORIES["trouble-counted"][0], "table-missing": [("log", {"what": "no_database", "error": "42P01"}), Gap("row")],
    "secret-made-up": [("log", {"what": "refused", "reason": "wrong_signature"})]}


class Check(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        self.ids = itertools.count()
        self.index = [self.made(cause, told) for cause, told in TOLD.items()]

    def made(self, cause, told, seed=1, entries=None):
        of, id = recording(told), f"r{next(self.ids)}"
        return {"id": id, "cause": cause, "pair": 0, "seed": seed, "meta": world.write(self.folder / id, of.entries if entries is None else entries, of.missing), "tries": ["TimeoutError"]}

    def said(self, *words):
        (self.folder / "index.json").write_text(json.dumps(self.index), encoding="utf-8")
        summary = self.folder / "summary.md"
        summary.unlink(missing_ok=True)
        with contextlib.redirect_stdout(io.StringIO()) as out, mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}):
            ended = check.main([str(self.folder), *(words or TOLD)])
        return ended, out.getvalue().splitlines(), summary.read_text(encoding="utf-8")

    def broken(self, why, *words):
        with self.assertRaisesRegex(Broken, why):
            self.said(*words)

    def test_19_in_each_recording_only_what_is_true_can_be_shown(self):
        ended, lines, text = self.said()
        self.assertEqual((ended, lines), (0, ["The table on 4 recordings: in 2 exactly the true cause has to be shown, in 2 none. 0 problems."]))
        self.assertEqual(text, f"### {lines[0]}\n\n")

    def test_19_what_the_table_gets_wrong_is_red(self):
        for what, place, cause, told, problem in (
            ("another one can be shown as well", 0, "mark-before-effect", [*TOLD["mark-before-effect"], *TOLD["trouble-counted"]], "trouble-counted could be shown as well"),
            ("the right one cannot be shown", 0, "mark-before-effect", [], "mark-before-effect cannot be shown"),
            ("one can be shown in the place of one that has no lines yet", 2, "table-missing", TOLD["trouble-counted"], "trouble-counted could be shown as well"),
            ("the same where the rows have a gap", 2, "table-missing", [*TOLD["trouble-counted"], Gap("row")], "trouble-counted could be shown as well"),
            ("one can be shown where nobody can know", 3, "secret-made-up", TOLD["trouble-counted"], "trouble-counted could be shown as well"),
        ):
            with self.subTest(what):
                before, self.index[place] = self.index[place], self.made(cause, told)
                ended, lines, text = self.said()
                self.assertEqual((ended, lines[1:]), (1, [f"{cause} 1: {problem}"]))
                self.assertIn("1 problems.", lines[0])
                self.assertEqual(text, f"### {lines[0]}\n\n- {lines[1]}\n\n")
                self.index[place] = before
        # All of them are said.
        self.index = [self.made(cause, TOLD["mark-before-effect"]) for cause in TOLD]
        self.assertEqual([self.said()[0], len(self.said()[1])], [1, 1 + 4])

    def test_19_what_was_asked_for_is_there_and_nothing_else(self):
        for what, index, why in (
            ("one was not recorded", [*self.index[:3], {"cause": "secret-made-up", "pair": 1, "seed": 1, "tries": []}], r"not recorded: \[\('secret-made-up', 1\)\]"),
            ("one is not even named", self.index[1:], r"not recorded: \[\('mark-before-effect', 1\)\]"),
            ("one is there twice", [*self.index, self.made("table-missing", [])], r"nobody asked for: \[\('table-missing', 1\)\]"),
            ("one of another seed", [*self.index[:3], self.made("secret-made-up", [], seed=2)], "not recorded.*nobody asked for"),
            ("one stands for two", [*self.index[:3], self.index[3] | {"id": "r0", "meta": self.index[0]["meta"]}], "one recording stands for two"),
            ("nothing", [], "not recorded"),
            ("one is empty", [*self.index[:3], self.made("secret-made-up", [], entries=[])], "nothing is in r"),
            ("one has changed", [*self.index[:3], self.index[3] | {"meta": "0" * 64}], "has changed"),
        ):
            with self.subTest(what):
                self.index = index
                self.broken(why)

    def test_19_every_one_of_a_whole_part_is_looked_at(self):
        # The largest of the four parts. It has causes of all kinds, and up to eight of each.
        part = max(("1/4", "2/4", "3/4", "4/4"), key=lambda one: len(chosen([one])))
        plan = chosen([part])
        self.index = [self.made(cause, STORIES[cause][0] if cause in STORIES else [], seed) for cause, seed in plan]
        ended, lines, _ = self.said(part)
        self.assertEqual((ended, f"The table on {len(plan)} recordings" in lines[0], len(plan) > 50), (0, True, True))
        # Whichever of them is wrong is found.
        for place in (0, 7, 50, len(plan) - 1):
            cause, seed = plan[place]
            before, self.index[place] = self.index[place], self.made(cause, TOLD["trouble-counted"], seed)
            ended, lines, _ = self.said(part)
            self.assertEqual((ended, f"{cause} {seed}: trouble-counted could be shown as well" in lines), (1, True), (cause, seed))
            self.index[place] = before

    def test_19_the_command_ends_as_it_found(self):
        for told, ended in ((TOLD["mark-before-effect"], 0), ([], 1)):
            self.index[0] = self.made("mark-before-effect", told)
            (self.folder / "index.json").write_text(json.dumps(self.index), encoding="utf-8")
            done = subprocess.run([sys.executable, "-B", "-m", "recorder.check", str(self.folder), *TOLD], cwd=ROOT, capture_output=True, text=True, timeout=60, env={"PATH": os.environ["PATH"]})
            self.assertEqual((done.returncode, "The table on" in done.stdout, done.stderr), (ended, True, ""))
