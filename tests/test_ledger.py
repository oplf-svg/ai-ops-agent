"""Row 39 of docs/contract.md: a request that could pass a limit is not sent."""

import json
import pathlib
import tempfile
import unittest

from agent import ledger
from agent.ledger import Ledger, Stopped, TooLong
from grader import Broken

BODY, OUTPUT = "x" * 8_000, 1_000
# 10,000 tokens that may be written to the cache, and 1,000 that may be written out: in millionths of a dollar.
SET_ASIDE = 1_750


def usage(input=1000, output=100, write=0, read=0):
    return {"input_tokens": input, "output_tokens": output, "cache_creation_input_tokens": write, "cache_read_input_tokens": read}


class Money(unittest.TestCase):
    def reserved(self, cap=1_000_000):
        money = Ledger(cap)
        return money, money.reserve(BODY, OUTPUT)

    def test_39_the_prices_are_those_of_the_page(self):
        # In billionths of a dollar a token, which is thousandths of a dollar for a million.
        self.assertEqual(ledger.PRICES, {"input": 100, "write": 125, "read": 10, "output": 500})
        self.assertEqual(ledger.LONG_PRICES, {name: 5 * price for name, price in ledger.PRICES.items()})

    def test_39_the_most_is_set_aside_before_it_is_sent(self):
        money, _ = self.reserved()
        self.assertEqual(money.spent, SET_ASIDE)
        self.assertEqual(Ledger(1_000_000).reserve("é" * 10, 1).most_input, 2_020)

    def test_39_nothing_passes_the_cap(self):
        money = Ledger(SET_ASIDE - 1)
        with self.assertRaisesRegex(Stopped, "cap"):
            money.reserve(BODY, OUTPUT)
        self.assertEqual(money.spent, 0)
        money = Ledger(SET_ASIDE)
        money.reserve(BODY, OUTPUT)
        with self.assertRaisesRegex(Stopped, "cap"):
            money.reserve("", 1)

    def test_39_a_prompt_that_is_too_long(self):
        Ledger(10**9).reserve("x" * 88_000, 1)
        with self.assertRaisesRegex(TooLong, "too long"):
            Ledger(10**9).reserve("x" * 88_001, 1)

    def test_39_what_was_used_takes_its_place(self):
        money, reservation = self.reserved()
        settled = money.settle(reservation, usage(input=1000, output=100, write=2000, read=3000))
        self.assertEqual((settled.cost, settled.prompt, money.spent, money.closed), (430, 6000, 430, ""))
        money, reservation = self.reserved()
        self.assertEqual(money.settle(reservation, {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": None}).cost, 150)

    def test_39_a_usage_that_cannot_be_true_is_not_believed(self):
        good = usage()
        for wrong in (
                None, {}, [], usage(input=0), usage(output=0), usage(input=-1), usage(input=1.5), usage(output=True), usage(input="10"),
                usage(read=-5), {name: value for name, value in good.items() if name != "output_tokens"}):
            with self.subTest(usage=wrong):
                money, reservation = self.reserved()
                self.assertEqual((money.settle(reservation, wrong).cost, money.spent), (SET_ASIDE, SET_ASIDE))

    def test_39_half_a_report_of_the_cache_leaves_all_paid(self):
        said = {"input_tokens": 2_000, "output_tokens": 100}
        read, written = {"cache_read_input_tokens": 10_000}, {"cache_creation_input_tokens": 500}
        parts = {"ephemeral_5m_input_tokens": 500, "ephemeral_1h_input_tokens": 0}
        for name, cache in (
                ("read alone", read), ("written alone", written), ("written is None", read | {"cache_creation_input_tokens": None}),
                ("read is None", written | {"cache_read_input_tokens": None}), ("only the parts", read | {"cache_creation": parts}),
                ("only the parts, and no read", {"cache_creation": parts}),
                ("the parts are more", read | written | {"cache_creation": {"ephemeral_5m_input_tokens": 501}}),
                ("the parts are less", read | written | {"cache_creation": {"ephemeral_5m_input_tokens": 499}}),
                ("the parts are no numbers", read | written | {"cache_creation": {"ephemeral_5m_input_tokens": "500"}}),
                ("the parts are no object", read | written | {"cache_creation": 500}),
                ("written for an hour", read | written | {"cache_creation": {"ephemeral_1h_input_tokens": 500}})):
            with self.subTest(name=name):
                money = Ledger(1_000_000)
                reservation = money.reserve("x" * 20_000, 1_000)
                settled = money.settle(reservation, said | cache)
                self.assertEqual((money.spent, settled.counted, settled.read), (reservation.amount // 1000, 0, 0))
        # Whole, with parts that add up, it is believed.
        money = Ledger(1_000_000)
        reservation = money.reserve("x" * 20_000, 1_000)
        settled = money.settle(reservation, said | read | written | {"cache_creation": parts})
        self.assertEqual((settled.counted, settled.read), (12_500, 10_000))

    def test_39_too_little_to_be_true_is_not_believed(self):
        # 8,000 bytes went in, and 2,000 came out.
        for low, cost in ((usage(input=399), SET_ASIDE), (usage(output=99), SET_ASIDE), (usage(input=400), 90)):
            with self.subTest(usage=low):
                money, reservation = self.reserved()
                self.assertEqual(money.settle(reservation, low, written="y" * 2_000).cost, cost)

    def test_39_a_prompt_cannot_shrink(self):
        money, reservation = self.reserved()
        settled = money.settle(reservation, usage(input=999), before=1000)
        self.assertEqual((settled.cost, settled.prompt), (SET_ASIDE, 1000))
        money, reservation = self.reserved()
        self.assertEqual(money.settle(reservation, usage(input=1000), before=1000).cost, 150)

    def test_39_more_than_can_be_closes_the_ledger(self):
        for wrong, cost in ((usage(input=10_001), SET_ASIDE), (usage(output=1_001), SET_ASIDE), (usage(input=200_000), 100_250)):
            with self.subTest(usage=wrong):
                money, reservation = self.reserved()
                self.assertEqual(money.settle(reservation, wrong).cost, cost)
                self.assertEqual(money.spent, cost)
                with self.assertRaisesRegex(Stopped, "more was used"):
                    money.reserve("", 1)


class OnDisk(unittest.TestCase):
    """The cap holds across starts, and whatever is not known to be free is not spent twice."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = pathlib.Path(temporary.name) / "money"

    def opened(self):
        money = Ledger.open(self.path)
        self.addCleanup(money.close)
        return money

    def test_39_three_starts_spend_one_cap(self):
        Ledger.create(self.path, 2 * SET_ASIDE).close()
        sent = 0
        for _ in range(3):
            with Ledger.open(self.path) as money:
                try:
                    money.reserve(BODY, OUTPUT)
                    sent += 1
                except Stopped:
                    pass
        self.assertEqual((sent, self.opened().spent), (2, 2 * SET_ASIDE))

    def test_39_it_is_on_disk_before_the_request_goes_out(self):
        with Ledger.create(self.path, 10**9) as money:
            reservation = money.reserve(BODY, OUTPUT)
            self.assertEqual(json.loads(self.path.read_text())["spent"], SET_ASIDE * 1000)
            money.settle(reservation, usage())
            self.assertEqual(json.loads(self.path.read_text())["spent"], 150_000)
        self.assertEqual(self.opened().spent, 150)

    def test_39_one_writer_at_a_time(self):
        first = Ledger.create(self.path, 10**9)
        with self.assertRaisesRegex(Broken, "another"):
            Ledger.open(self.path)
        first.close()
        self.opened()

    def test_39_a_ledger_that_is_not_there_is_not_made_up(self):
        with self.assertRaisesRegex(Broken, "no ledger"):
            Ledger.open(self.path)
        self.assertFalse(self.path.exists())
        Ledger.create(self.path, 10**9).close()
        with self.assertRaisesRegex(Broken, "already"):
            Ledger.create(self.path, 10**9)

    def test_39_a_ledger_that_cannot_be_read_sends_nothing(self):
        good = {"id": "a", "cap": 5, "spent": 0, "asked": 0, "closed": ""}
        for wrong in ("", "{", "[]", json.dumps(good | {"spent": -1}), json.dumps(good | {"cap": 1.5}), json.dumps(good | {"closed": None}),
                      json.dumps({name: value for name, value in good.items() if name != "spent"})):
            with self.subTest(content=wrong):
                self.path.write_text(wrong)
                with self.assertRaisesRegex(Broken, "cannot be read"):
                    Ledger.open(self.path)

    def test_39_a_ledger_that_goes_or_changes_sends_nothing_more(self):
        for change in (self.path.unlink, lambda: self.path.write_text('{"id": "a", "cap": 9000000, "spent": 0, "asked": 0, "closed": ""}')):
            with self.subTest(change=change):
                self.path.unlink(missing_ok=True)
                with Ledger.create(self.path, 10**9) as money:
                    money.reserve(BODY, OUTPUT)
                    change()
                    with self.assertRaisesRegex(Broken, "gone or changed"):
                        money.reserve(BODY, OUTPUT)

    def test_39_a_closed_ledger_stays_closed(self):
        with Ledger.create(self.path, 10**9) as money:
            money.settle(money.reserve(BODY, OUTPUT), usage(output=OUTPUT + 1))
        with self.assertRaisesRegex(Stopped, "more was used"):
            self.opened().reserve("", 1)

    def test_39_a_link_to_the_ledger_is_not_taken(self):
        link = self.path.with_name("link")
        link.symlink_to(self.path)
        with self.assertRaisesRegex(Broken, "a link"):
            Ledger.create(link, 10**9)
        self.assertFalse(self.path.exists())
        with Ledger.create(self.path, 10**9):
            with self.assertRaisesRegex(Broken, "a link"):
                Ledger.open(link)

    def test_39_a_ledger_reached_through_a_linked_folder_is_the_same_one(self):
        folder = self.path.parent / "there"
        folder.symlink_to(self.path.parent)
        with Ledger.create(self.path, 10**9):
            with self.assertRaisesRegex(Broken, "another writer"):
                Ledger.open(folder / "money")

    def test_39_a_ledger_with_two_names_is_not_taken(self):
        other = self.path.with_name("other")
        with Ledger.create(self.path, 10**9) as money:
            other.hardlink_to(self.path)
            with self.assertRaisesRegex(Broken, "two names"):
                money.reserve(BODY, OUTPUT)
        for path in (self.path, other):
            with self.subTest(path=path.name), self.assertRaisesRegex(Broken, "two names"):
                Ledger.open(path)

    def test_39_what_is_paid_is_the_sum_of_what_is_said(self):
        with Ledger.create(self.path, 10**9) as money:
            said = sum(money.settle(money.reserve("x" * size, 3), usage(input=1001 + size, output=3)).cost for size in (0, 1, 2))
            # Never written down as less than it is, and in whole millionths of a dollar.
            said += money.reserve("y", 1).amount // 1000
        self.assertEqual(self.opened().spent, said)
        self.assertEqual(json.loads(self.path.read_text())["spent"] % 1000, 0)

    def test_39_the_runs_that_were_asked_are_counted(self):
        with Ledger.create(self.path, 10**9) as money:
            money.begin()
            money.begin()
        self.assertEqual(self.opened().asked, 2)
