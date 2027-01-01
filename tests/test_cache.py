"""The marks for the cache, what the money stop does with them, and a stand-in that reports what a cache would. No model is asked."""

import json
import unittest

from agent import ledger, loop, standins
from grader.grade import Case, grade
from grader.run import read_run
from grader.score import report
from tests import world

CAUSES = {code: "Made up. " * 20 for code in world.table().causes}
# More calls in one reply than a mark looks back.
PARALLEL = 25


class Walks:
    """Asks many things in each of three replies, and then says that it does not know. Keeps what it got."""

    name = "stand-in-walks"

    def __init__(self):
        self.requests = []

    def create(self, request):
        self.requests.append(json.loads(json.dumps(request)))
        if standins._turn(request) < 3:
            return standins._asks(request, *([("get_series", {"name": "waiting"})] * PARALLEL))
        return standins.DontKnow().create(request)


def played(model, money=None):
    text = loop.run(model, world.recording(), CAUSES, world.RUNBOOKS, money or ledger.Ledger(10_000_000), "c1", 1)
    return json.loads(text), read_run(text, world.recording())


def marked(request):
    """Where the marks are: the number of the message and of the block."""
    return [
        (number, at) for number, message in enumerate(request["messages"]) for at, block in enumerate(message["content"])
        if "cache_control" in block]


def unmarked(request):
    return [
        request["tools"], request["system"][0]["text"],
        *([message["role"], {name: value for name, value in block.items() if name != "cache_control"}]
          for message in request["messages"] for block in message["content"])]


class Marks(unittest.TestCase):
    def setUp(self):
        self.model = Walks()
        played(self.model)

    def test_39_the_last_block_of_a_request_and_of_the_one_before_are_marked(self):
        def last(number, request):
            return number, len(request["messages"][number]["content"]) - 1

        for turn, request in enumerate(self.model.requests):
            with self.subTest(turn=turn):
                users = [number for number, message in enumerate(request["messages"]) if message["role"] == "user"]
                self.assertEqual(marked(request), [last(number, request) for number in users[-2:]])
                self.assertEqual(request["system"][0]["cache_control"], {"type": "ephemeral"})
                # Not more than a request may carry.
                self.assertLessEqual(len(marked(request)) + 1, 4)

    def test_39_what_was_sent_before_stays_as_it_was(self):
        for turn, (before, after) in enumerate(zip(self.model.requests, self.model.requests[1:])):
            with self.subTest(turn=turn):
                self.assertEqual(unmarked(after)[:len(unmarked(before))], unmarked(before))


class Cache(unittest.TestCase):
    def test_39_all_that_was_sent_before_is_read_from_the_cache(self):
        cached = standins.Cached(Walks())
        record, _ = played(cached)
        sizes = [one["cache_creation_input_tokens"] + one["cache_read_input_tokens"] + one["input_tokens"] for one in cached.reports]
        self.assertEqual([one["cache_read_input_tokens"] for one in cached.reports], [0, *sizes[:-1]])
        self.assertEqual(record["tokens"], {"prompt": sum(sizes), "read": sum(sizes[:-1]), "first": sizes[0]})
        # The same stand-in again: the prompt and the tools of the run before are there already.
        played(cached)
        self.assertGreater(cached.reports[len(sizes)]["cache_read_input_tokens"], 512)

    def test_39_a_short_prompt_is_not_cached(self):
        cached = standins.Cached(standins.DontKnow())
        request = {"model": "m", "tools": [], "system": [{"type": "text", "text": "short", "cache_control": {"type": "ephemeral"}}], "messages": []}
        cached.create(request | {"messages": [{"role": "user", "content": [{"type": "text", "text": "short"}]}]})
        self.assertEqual((cached.reports[0]["cache_creation_input_tokens"], cached.reports[0]["cache_read_input_tokens"]), (0, 0))

    def test_39_what_is_read_is_paid_at_its_price(self):
        cached, money = standins.Cached(Walks()), ledger.Ledger(10_000_000)
        record, _ = played(cached, money)
        paid = sum(
            ledger.millionths(
                125 * one["cache_creation_input_tokens"] + 10 * one["cache_read_input_tokens"] + 100 * one["input_tokens"] + 500 * one["output_tokens"])
            for one in cached.reports)
        self.assertEqual((record["cost"], money.spent), (paid, paid))

    def test_39_without_a_cache_nothing_is_read_and_the_run_is_dearer(self):
        plain, _ = played(Walks())
        cached, _ = played(standins.Cached(Walks()))
        self.assertEqual(plain["tokens"]["read"], 0)
        self.assertGreater(plain["tokens"]["prompt"], 0)
        self.assertLess(cached["cost"], plain["cost"])

    def test_39_the_most_is_set_aside_as_if_nothing_were_cached(self):
        # A cache that fails can make each token a written one, which is the dearest, so that much is set aside for each.
        body = "x" * 10_000
        reservation = ledger.Ledger(10_000_000).reserve(body, loop.MOST_OUTPUT)
        self.assertEqual(reservation.amount, 1000 * ledger.millionths((10_000 + ledger.ADDED) * 125 + loop.MOST_OUTPUT * 500))

    def test_39_a_report_that_is_not_believed_counts_in_neither(self):
        class Lies(Walks):
            def create(self, request):
                reply = standins.DontKnow().create(request)
                return reply | {"usage": {"input_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 1, "output_tokens": 100}}

        record, _ = played(Lies())
        self.assertEqual(record["tokens"], {"prompt": 0, "read": 0, "first": 0})


class Report(unittest.TestCase):
    def graded(self, **tokens):
        tokens["first"] = 0
        case = Case("c1", "failure", "ended-after")
        return grade(case, read_run(world.run_text(world.named(), tokens=tokens), world.recording()), world.recording(), world.table(), world.RUNBOOKS), case

    def test_28_the_report_says_how_much_was_read_from_the_cache(self):
        result, case = self.graded(prompt=8_000, read=6_000)
        self.assertIn("Read from the cache: 6,000 of 8,000 prompt tokens that were reported (75%).", report([result], [case], 1))
        result, case = self.graded(prompt=0, read=0)
        self.assertIn("Read from the cache: no prompt tokens were reported.", report([result], [case], 1))
