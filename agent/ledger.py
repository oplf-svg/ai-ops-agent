"""The money stop. The most that a request can cost is set aside before it is sent, and nothing is sent that could pass the cap.

The prices are those of Claude Haiku 5.5 on platform.claude.com/docs/en/about-claude/pricing, read on 31 December 2026, in
billionths of a dollar a token. A request whose prompt has more than 100,000 tokens, cached ones too, pays the higher ones.

What the model says it used is believed only if it can be true. If it cannot, what was set aside stays paid.
"""

import dataclasses

PRICES = {"input": 100, "write": 125, "read": 10, "output": 500}
LONG_PRICES = {"input": 500, "write": 625, "read": 50, "output": 2500}
LONG_ABOVE = 100_000
# No request with a longer prompt is sent. A token is at least one byte, and the service adds a little of its own.
MOST_INPUT, ADDED = 90_000, 2_000
COUNTS = (("input", "input_tokens"), ("write", "cache_creation_input_tokens"), ("read", "cache_read_input_tokens"), ("output", "output_tokens"))


class Stopped(Exception):
    """The request is not sent."""


@dataclasses.dataclass(frozen=True)
class Reservation:
    most_input: int
    most_output: int
    amount: int


@dataclasses.dataclass(frozen=True)
class Settled:
    # In millionths of a dollar, rounded up.
    cost: int
    # The tokens of the prompt, which only grows in a run.
    prompt: int


def millionths(billionths):
    return -(-billionths // 1000)


def _counted(usage, before):
    """The four counts, or None if they cannot be true."""
    if not isinstance(usage, dict):
        return None
    counts = {}
    for kind, name in COUNTS:
        value = usage.get(name)
        if value is None and kind in ("write", "read"):
            value = 0
        if type(value) is not int or value < 0:
            return None
        counts[kind] = value
    prompt = counts["input"] + counts["write"] + counts["read"]
    if not prompt or not counts["output"] or prompt < before:
        return None
    return counts


class Ledger:
    """One for all runs that share a cap. The cap is in millionths of a dollar."""

    def __init__(self, cap):
        self._cap, self._spent = cap * 1000, 0
        # Why nothing more is sent, if something was found that should not be.
        self.closed = ""

    @property
    def spent(self):
        return millionths(self._spent)

    def reserve(self, body, most_output):
        if self.closed:
            raise Stopped(self.closed)
        most_input = len(body.encode("utf-8")) + ADDED
        if most_input > MOST_INPUT:
            raise Stopped("a prompt that is too long")
        # Writing to the cache is the dearest way in which a token can go in.
        amount = most_input * PRICES["write"] + most_output * PRICES["output"]
        if self._spent + amount > self._cap:
            raise Stopped("the cap")
        self._spent += amount
        return Reservation(most_input, most_output, amount)

    def settle(self, reservation, usage, before=0):
        """Puts what was used in the place of what was set aside. Until then, and if this is never called, the whole stays paid."""
        counts = _counted(usage, before)
        if counts is None:
            return Settled(millionths(reservation.amount), before)
        prompt = counts["input"] + counts["write"] + counts["read"]
        prices = LONG_PRICES if prompt > LONG_ABOVE else PRICES
        amount = sum(counts[kind] * prices[kind] for kind, _ in COUNTS)
        if prompt > reservation.most_input or counts["output"] > reservation.most_output:
            # The bound is wrong or the counter is. Either way nobody knows what the next request costs.
            amount = max(amount, reservation.amount)
            self.closed = "more was used than can be"
        self._spent += amount - reservation.amount
        return Settled(millionths(amount), prompt)
