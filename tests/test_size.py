"""How long the prompts get with stand-ins, and what that can cost at most. No model is asked."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest

from agent import ledger, loop
from eval import size
from grader.causes import read_table
from tests import world

# Not every character is one byte.
CAUSES = {"ended-after": "Made up, by René.", "counted-twice": "Made up."}


class Sizes(unittest.TestCase):
    def measured(self, recording=None):
        return size.measure({"c1": recording or world.recording()}, CAUSES, world.RUNBOOKS)

    def test_the_least_is_one_request_as_the_loop_sends_it(self):
        (least,) = self.measured()["least"]
        body = json.dumps(loop.first_request(size.MODEL, CAUSES, world.RUNBOOKS), ensure_ascii=False)
        self.assertEqual((least.requests, least.stopped_by), ((len(body.encode()),), "end_turn"))

    def test_the_reader_reads_with_every_tool_and_sends_its_history_again(self):
        # The world of the tests has two events, so there is no second turn of histories.
        (much,) = self.measured()["much"]
        self.assertEqual((len(much.requests), much.stopped_by), (5, "end_turn"))
        self.assertEqual(list(much.requests), sorted(set(much.requests)))
        self.assertEqual(much.tools, ("get_history", "get_row", "get_series", "list_processes", "search"))

    def test_no_call_of_the_reader_is_an_error(self):
        (much,) = self.measured()["much"]
        self.assertEqual(much.errors, 0)
        # Also where a source has no entry at all.
        (much,) = self.measured(world.recording(*world.ENDED[:2], raw={}))["much"]
        self.assertEqual(much.errors, 0)

    def test_a_search_asks_for_what_most_entries_have(self):
        self.assertEqual(size._widest(world.recording(), "row"), ("shop", "north"))
        self.assertIsNone(size._widest(world.recording(world.ENDED[0], raw={}), "log"))

    def test_the_twins_and_controls_are_measured_with_the_open_view(self):
        found = self.measured()
        for name in ("much, twins", "much, controls"):
            with self.subTest(name=name):
                (opened,), (own,) = found[name], found["much"]
                self.assertEqual((len(opened.requests), opened.errors), (len(own.requests), 0))
                self.assertGreater(sum(opened.requests), sum(own.requests) + 100)
        # Only as many as there are texts.
        many = size.measure({f"c{number:03d}": world.recording() for number in range(41)}, CAUSES, world.RUNBOOKS)
        self.assertEqual([len(many[name]) for name in ("much", "much, twins", "much, controls")], [41, 40, 40])

    def test_the_most_it_can_cost_is_what_the_money_stop_sets_aside(self):
        body = "x" * 5_000
        self.assertEqual(size.at_most((5_000, 5_000)), 2 * ledger.millionths(ledger.Ledger(10_000_000).reserve(body, loop.MOST_OUTPUT).amount))
        longest = "x" * (ledger.MOST_INPUT - ledger.ADDED)
        self.assertEqual(size.MOST_OF_A_RUN, loop.MOST_REQUESTS * ledger.millionths(ledger.Ledger(10_000_000).reserve(longest, loop.MOST_OUTPUT).amount))

    def test_a_run_that_grows_too_long_is_counted_as_that(self):
        long = {f"cause-{number}": "Made up. " * 100 for number in range(100)}
        found = size.measure({"c1": world.recording()}, long, world.RUNBOOKS)
        self.assertEqual([(run.requests, run.stopped_by) for run in found["least"]], [((), "prompt_too_long")])
        self.assertIn("1 of 1 ended as too long", size.report(found))

    def test_the_numbers_stand_in_the_report(self):
        found = {"least": [size.Measured((1_000,), "end_turn", ())], "much": [
            size.Measured((1_000, 2_000), "end_turn", ()), size.Measured((1_000, 9_000), "end_turn", (), 2), size.Measured((1_000, 4_000), "end_turn", ())]}
        text = size.report(found)
        self.assertIn("| much | 3 | 2 | 2,000 to 4,000 to 9,000 | 3,000 to 5,000 to 10,000 |", text)
        self.assertIn("much: 0 of 3 ended as too long, 2 calls came back as an error.", text)
        # The middle run: 2 requests of 1,000 and 4,000 bytes.
        self.assertIn(f"| {size.at_most((1_000, 4_000)) / 1_000_000:.4f} |", text)

    def test_it_reads_the_folder_that_it_is_given(self):
        with tempfile.TemporaryDirectory() as name:
            world.write(pathlib.Path(name) / "c1", world.ENDED)
            (pathlib.Path(name) / "index.json").write_text("[]")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(size.main([name]), 0)
        self.assertIn("1 recordings", out.getvalue())
        self.assertIn("| much | 1 |", out.getvalue())
        causes = read_table(size.CAUSES.read_text(encoding="utf-8")).causes
        self.assertIn(f"{len(causes)} causes", out.getvalue())

    def test_an_empty_folder_is_not_measured(self):
        with tempfile.TemporaryDirectory() as name, self.assertRaisesRegex(ValueError, "no recordings"), contextlib.redirect_stdout(io.StringIO()):
            size.main([name])
