"""Rows 8 and 19 of docs/contract.md: the lines of evidence/causes.txt. What is told here is made up.

Of each cause there is one story in which only it can be shown, and below it what else could have happened. Each line of a cause is needed
in one of them: tests/wrong.py takes the lines out, one after the other.
"""

import collections
import json
import pathlib
import unittest

from grader.causes import read_table
from grader.fields import LETTER
from grader.recording import Recording, read_entry
from tests.wrong import each_line_out

ROOT = pathlib.Path(__file__).resolve().parent.parent


def text():
    return (ROOT / "evidence" / "causes.txt").read_text(encoding="utf-8")


def table():
    return read_table(text())


def log(what, event="e1", **more):
    return "log", {"what": what, "event": event, **more}


def about_nothing(what, **more):
    return "log", {"what": what, **more}


def front(status, event="e1"):
    return "front", {"event": event, "status": status}


def row(table, **more):
    return "row", {"table": table, **more}


def inbox(state, event="e1", **more):
    return row("inbox", event=event, state=state, **({"attempts": 1} | more))


def order(event="e1", shop="north", cents=500):
    return row("orders", event=event, shop=shop, cents=cents)


def total(cents, shop="north"):
    return row("totals", shop=shop, cents=cents)


def ended(exit=137, kind="worker"):
    return "process", {"kind": kind, "exit": exit}


def still_runs(kind="worker"):
    return "process", {"kind": kind}


def answers(value):
    return "series", {"name": "database_answers", "value": value}


class Gap:
    """A source that was not recorded all the time."""

    def __init__(self, source):
        self.source = source


# What is there in every recording: another event that took its way, and a database that answers.
BEFORE = [("series", {"name": "waiting", "value": 0}), answers(1), front(202, "e9"), log("stored", "e9"), log("done", "e9", attempt=1)]
AT_THE_END = [inbox("done", "e9"), order("e9", "west", 900), total(900, "west")]


def recording(told):
    """One after the other."""
    entries = [*BEFORE, *(one for one in told if not isinstance(one, Gap)), *AT_THE_END]
    return Recording(
        [read_entry(json.dumps({"id": f"{LETTER[source]}-story{chr(97 + number)}", "at": 100 * number, "source": source, **values})) for number, (source, values) in enumerate(entries)],
        [(one.source, 0, 1) for one in told if isinstance(one, Gap)])


# The story, and what else could have happened: its words, what can be shown then, and what is told.
STORIES = {
    "body-too-large": ([about_nothing("refused", reason="too_large")], [
        ("another reason", [], [about_nothing("refused", reason="malformed")]),
        ("a wrong signature", [], [about_nothing("refused", reason="wrong_signature")]),
    ]),
    "worker-ended-before-commit": ([front(202), log("stored"), ended(), log("done", attempt=2)], [
        ("it is done at its first attempt", [], [front(202), ended(), log("done", attempt=1)]),
        ("it was already done when the worker ended", [], [log("done", attempt=2), ended()]),
        ("the worker stood still, and says that it lost its claim", ["worker-paused-past-claim"], [still_runs(), log("lost_claim", attempt=1), log("done", attempt=2)]),
        ("its first attempt failed, and another worker ended", [], [log("failed", attempt=1, error="55P03"), ended(), log("done", attempt=2)]),
        ("nobody takes it again", [], [front(202), ended()]),
        ("its second attempt failed as well", [], [ended(), log("failed", attempt=2, error="55P03")]),
        ("it is done only at its third attempt", [], [ended(), log("failed", attempt=2, error="55P03"), log("done", attempt=3)]),
        ("a copy of the API ended", [], [ended(kind="api"), log("done", attempt=2)]),
        ("a worker ended by itself", [], [ended(1), log("done", attempt=2)]),
        ("the log has a gap", [], [ended(), log("done", attempt=2), Gap("log")]),
    ]),
    "worker-ended-after-commit": ([front(202), log("stored"), ended(), inbox("done"), order()], [
        ("there is no order", ["mark-before-effect"], [front(202), ended(), inbox("done")]),
        ("there is no order, but another body under its id", ["mark-before-effect"], [ended(), inbox("done"), row("conflicts", event="e1")]),
        ("somebody says that it is done", [], [log("done", attempt=1), ended(), inbox("done"), order()]),
        ("it is done at its second attempt", [], [ended(), inbox("done", attempts=2), order()]),
        ("it is not done", [], [ended(), inbox("working"), order()]),
        ("it failed and was not ours any more, and another worker ended", [], [log("failed", attempt=1, error="57P01"), log("given_back", attempt=1, state="not_ours"), ended(), inbox("done"), order()]),
        ("no worker ended", [], [still_runs(), inbox("done"), order()]),
        ("a copy of the API ended", [], [ended(kind="api"), inbox("done"), order()]),
        ("the order is of another event", ["mark-before-effect"], [ended(), inbox("done"), inbox("waiting", "e2", attempts=0), order("e2")]),
        ("the log has a gap", [], [ended(), inbox("done"), order(), Gap("log")]),
    ]),
    "worker-paused-past-claim": ([log("stored"), log("done", attempt=2), log("lost_claim", attempt=1)], [
        ("the database did not answer for a while", [], [answers(0), log("done", attempt=2), log("lost_claim", attempt=1)]),
        ("nobody says that it is done", [], [log("stored"), log("lost_claim", attempt=1)]),
        ("another event is done", [], [log("done", "e2", attempt=1), log("lost_claim", attempt=1)]),
        ("nobody lost a claim", [], [log("stored"), log("done", attempt=1)]),
        ("nobody knows whether the database answered", [], [log("done", attempt=2), log("lost_claim", attempt=1), Gap("series")]),
    ]),
    "transaction-ended-by-database": ([log("failed", error="25P03", attempt=1)], [
        ("the transaction took too long, and may have worked all the time", [], [log("failed", error="25P04", attempt=1)]),
        ("somebody ended the connection", [], [log("failed", error="57P01", attempt=1)]),
        ("a row was not free", [], [log("failed", error="55P03", attempt=1)]),
        ("it was not a step of a worker", [], [about_nothing("not_ready", error="25P03")]),
    ]),
    "commit-answer-lost": ([log("failed", error="broken", attempt=1), log("given_back", state="not_ours", attempt=1), inbox("done")], [
        ("another one took it", [], [log("failed", error="broken", attempt=1), log("given_back", state="not_ours", attempt=1), log("done", attempt=2), inbox("done")]),
        ("it was the API that heard nothing", [], [log("not_stored", error="broken"), log("given_back", state="not_ours", attempt=1), inbox("done")]),
        ("another event failed", [], [log("failed", "e2", error="broken", attempt=1), log("given_back", state="not_ours", attempt=1), inbox("done")]),
        ("somebody ended the connection", [], [log("failed", error="57P01", attempt=1), log("given_back", state="not_ours", attempt=1), inbox("done")]),
        ("nothing says that a step failed", [], [log("given_back", state="not_ours", attempt=1), inbox("done")]),
        ("it waits", [], [log("failed", error="broken", attempt=1), log("given_back", state="waiting", attempt=1), inbox("done")]),
        ("it is not done", [], [log("failed", error="broken", attempt=1), log("given_back", state="not_ours", attempt=1), inbox("working")]),
        ("another event was given back", [], [log("failed", error="broken", attempt=1), log("given_back", "e2", state="not_ours", attempt=1), inbox("done")]),
        ("another event is done", [], [log("failed", error="broken", attempt=1), log("given_back", state="not_ours", attempt=1), inbox("working"), inbox("done", "e2")]),
        ("the log has a gap", [], [log("failed", error="broken", attempt=1), log("given_back", state="not_ours", attempt=1), inbox("done"), Gap("log")]),
    ]),
    "store-answer-lost": ([log("not_stored", error="broken"), front(503), front(200)], [
        ("it was stored only later, and then the shop sent it once more", [], [log("not_stored", error="broken"), front(503), front(202), front(200)]),
        ("it was there before", [], [front(202), log("not_stored", error="broken"), front(503), front(200)]),
        ("the database was away", [], [log("not_stored", error="broken"), front(503), answers(0), front(200)]),
        ("the database hung", [], [log("not_stored", error="timeout"), front(503), front(200)]),
        ("somebody ended the connection", [], [log("not_stored", error="57P01"), front(503), front(200)]),
        ("it was a worker that heard nothing", [], [log("failed", error="broken", attempt=1), front(503), front(200)]),
        ("the shop does not send it again", [], [log("not_stored", error="broken"), front(503)]),
        ("only another event was there already", [], [log("not_stored", error="broken"), front(503), front(200, "e2")]),
        ("it was there already before that, and not after it", [], [front(200), log("not_stored", error="broken"), front(503)]),
        ("nobody knows what the shop heard before", [], [log("not_stored", error="broken"), front(503), front(200), Gap("front")]),
        ("nobody knows whether the database answered", [], [log("not_stored", error="broken"), front(503), front(200), Gap("series")]),
    ]),
    "database-restarted": ([about_nothing("no_database", error="refused"), answers(0), answers(1)], [
        ("it was just starting", ["database-restarted"], [about_nothing("no_database", error="57P03"), answers(1)]),
        ("everybody only waited", [], [about_nothing("no_database", error="timeout"), answers(0), answers(1)]),
        ("it does not come back", [], [about_nothing("no_database", error="refused"), answers(0)]),
        ("something else counts up", [], [about_nothing("no_database", error="refused"), ("series", {"name": "waiting", "value": 1})]),
    ]),
    "mark-before-effect": ([front(202), ended(), inbox("done")], [
        ("its order is there", ["worker-ended-after-commit"], [front(202), ended(), inbox("done"), order()]),
        ("no worker ended", [], [front(202), still_runs(), inbox("done")]),
        ("a worker ended by itself", [], [front(202), ended(1), inbox("done")]),
        ("a copy of the API ended", [], [front(202), ended(kind="api"), inbox("done")]),
        ("it is aside", [], [ended(), inbox("aside")]),
        ("a table is gone", [], [ended(), inbox("done"), Gap("row")]),
    ]),
    "trouble-counted": ([log("given_back", state="aside", reason="database_trouble", attempt=5)], [
        ("it waits and is tried again", [], [log("given_back", state="waiting", reason="database_trouble", attempt=1)]),
        ("it is aside for another reason", [], [log("given_back", state="aside", reason="step_failed", attempt=5)]),
    ]),
    "unreadable-dropped": ([about_nothing("no_database", error="unreadable"), inbox("done")], [
        ("it is aside with a reason", [], [about_nothing("no_database", error="unreadable"), inbox("aside", reason="not_json")]),
        ("its order is there", [], [about_nothing("no_database", error="unreadable"), inbox("done"), order()]),
        ("there was another error", [], [about_nothing("no_database", error="other"), inbox("done")]),
        ("a table is gone", [], [about_nothing("no_database", error="unreadable"), inbox("done"), Gap("row")]),
    ]),
    "total-not-added": ([order("e1", cents=500), order("e2", cents=700), total(700)], [
        ("the total is right", [], [order("e1", cents=500), order("e2", cents=700), total(1200)]),
        ("one order was counted twice", [], [order("e1", cents=500), order("e2", cents=700), total(1700)]),
        ("the shop has only one order", [], [order("e1", cents=500), total(500), order("e2", shop="south", cents=700)]),
        ("it is the amount of an order of another shop", [], [order("e1", cents=500), order("e2", cents=700), order("e3", shop="south", cents=300), order("e4", shop="south", cents=400), total(300)]),
        ("two orders have the same amount", [], [order("e1", cents=500), order("e2", cents=500), total(1000)]),
    ]),
}


class Stories(unittest.TestCase):
    def test_19_of_each_cause_that_has_lines_there_is_a_story_in_which_only_it_can_be_shown(self):
        self.assertEqual(set(STORIES), {cause for cause, needs in table()._needs.items() if needs})
        for cause, (told, _) in STORIES.items():
            with self.subTest(cause):
                self.assertEqual(table().possible(recording(told)), {cause})

    def test_08_what_else_could_have_happened(self):
        for cause, (_, others) in STORIES.items():
            for words, shown, told in others:
                with self.subTest(cause, words=words):
                    self.assertEqual(table().possible(recording(told)), set(shown))

    def test_08_every_line_is_taken_out_once(self):
        """What tests/wrong.py does not take out could be a line that nobody needs."""
        needs = table()._needs
        lines = {cause: len(of) for cause, of in needs.items() if of}
        # A blank line hides none, and whose a line is does not count as one.
        for written in (text(), text().replace("\n  ", "\n\n  # owner\n  ")):
            self.assertEqual(collections.Counter(cause for cause, *_ in each_line_out(written)), lines)
        for cause, number, _, without in each_line_out(text()):
            changed = read_table(without)._needs
            # One of the lines of this cause is gone or says less, and every other cause is as it was.
            self.assertEqual({other for other in needs if changed[other] != needs[other]}, {cause})
            self.assertLess(sum(len(line.where) for line in changed[cause]), sum(len(line.where) for line in needs[cause]))
