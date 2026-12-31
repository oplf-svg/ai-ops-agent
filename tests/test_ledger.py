"""Row 39 of docs/contract.md: a request that could pass a limit is not sent."""

import unittest

from agent import ledger
from agent.ledger import Ledger, Stopped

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
        with self.assertRaisesRegex(Stopped, "too long"):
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
