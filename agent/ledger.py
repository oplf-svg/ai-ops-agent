"""The money stop. The most that a request can cost is set aside before it is sent, and nothing is sent that could pass the cap.

The prices are those of Claude Haiku 5.5 on platform.claude.com/docs/en/about-claude/pricing, read on 31 December 2026, in
billionths of a dollar a token. A request whose prompt has more than 100,000 tokens, cached ones too, pays the higher ones.

What the model says it used is believed only if it can be true: not less than a token for each 20 bytes that went in or came out,
and not less than the prompt before. If it cannot be, what was set aside stays paid. A report that is too low and still within
those limits cannot be noticed from here.

A ledger in a file holds its cap over all starts. It is written before the request that it is for goes out, only one writer can have
it open, and it is never made up again: without the file, or with one that cannot be read, nothing is sent. It has one name: a link to
it, or a second name, would be a second lock. A copy of it, or an old one that is put back, cannot be noticed here.

What is paid is counted in whole millionths of a dollar, so that it is the sum of what the runs say that they cost.
"""

import dataclasses
import fcntl
import json
import os
import pathlib
import stat
import uuid

from grader import Broken, strict

PRICES = {"input": 100, "write": 125, "read": 10, "output": 500}
LONG_PRICES = {"input": 500, "write": 625, "read": 50, "output": 2500}
LONG_ABOVE = 100_000
# No request with a longer prompt is sent. A token is at least one byte, and the service adds a little of its own. The bytes of a
# thinking signature count too: earlier thinking is billed at its full length, and the documents say not to rely on how long a
# signature is, so nothing shorter is known to be safe.
MOST_INPUT, ADDED = 90_000, 2_000
# A token is hardly ever longer. Whoever says that fewer were used than that has counted wrong.
BYTES_A_TOKEN = 20
COUNTS = (("input", "input_tokens"), ("write", "cache_creation_input_tokens"), ("read", "cache_read_input_tokens"), ("output", "output_tokens"))


class Stopped(Exception):
    """The request is not sent."""


class TooLong(Stopped):
    """The request is not sent because of its own length, and not because of the money."""


@dataclasses.dataclass(frozen=True)
class Reservation:
    least_input: int
    most_input: int
    most_output: int
    amount: int


@dataclasses.dataclass(frozen=True)
class Settled:
    # In millionths of a dollar, rounded up.
    cost: int
    # The tokens of the prompt, which only grows in a run.
    prompt: int
    # Of a report that was believed: the tokens of the prompt, and those of them that were read from the cache.
    counted: int = 0
    read: int = 0


def _real(path):
    """The one path under which a ledger is locked, also if a folder on the way to it is a link."""
    path = pathlib.Path(path)
    if path.is_symlink():
        raise Broken("a link is not taken for a ledger")
    return path.resolve()


def _alone(path):
    found = os.lstat(path)
    if not stat.S_ISREG(found.st_mode) or found.st_nlink != 1:
        raise Broken("the ledger is a link or has two names")


def _locked(path):
    handle = os.open(f"{path}.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(handle)
        raise Broken("another writer has the ledger") from None
    return handle


def _write_through(path, text):
    """The whole file or the old one, and on the disk when this returns."""
    temporary = pathlib.Path(f"{path}.new")
    with temporary.open("w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def _read(content):
    try:
        data = strict.loads(content, 1_000)
        right = (
            isinstance(data, dict) and set(data) == {"id", "cap", "spent", "asked", "closed"} and isinstance(data["id"], str)
            and isinstance(data["closed"], str) and all(type(data[name]) is int and data[name] >= 0 for name in ("cap", "spent", "asked")))
    except ValueError:
        right = False
    if not right:
        raise Broken("the ledger cannot be read")
    return data


def millionths(billionths):
    return -(-billionths // 1000)


def _whole(billionths):
    """Rounded up to a whole millionth, which is what is written down as paid."""
    return 1000 * millionths(billionths)


def _cache_said_whole(usage):
    """Whether both counts of the cache are there or neither, and the parts of what was written, if they are given, are all of it. A
    report of one half would make the other half free.
    """
    written, read = usage.get("cache_creation_input_tokens"), usage.get("cache_read_input_tokens")
    if (written is None) != (read is None):
        return False
    parts = usage.get("cache_creation")
    if parts is None:
        return True
    if not isinstance(parts, dict) or not all(type(count) is int and count >= 0 for count in parts.values()):
        return False
    # Nothing is kept for an hour, which has a higher price, so nothing can have been written for one.
    return written == sum(parts.values()) and not parts.get("ephemeral_1h_input_tokens")


def _counted(usage):
    """The four counts, or None if this is no report of them."""
    if not isinstance(usage, dict) or not _cache_said_whole(usage):
        return None
    counts = {}
    for kind, name in COUNTS:
        value = usage.get(name)
        if value is None and kind in ("write", "read"):
            value = 0
        if type(value) is not int or value < 0:
            return None
        counts[kind] = value
    return counts


class Ledger:
    """One for all runs that share a cap. The cap is in millionths of a dollar. Made like this it lasts as long as the process; `create`
    and `open` give one in a file.
    """

    def __init__(self, cap):
        self._cap, self._spent = cap * 1000, 0
        # Why nothing more is sent, if something was found that should not be.
        self.closed = ""
        self.path, self.id, self._content, self._lock = None, "", None, None
        # How many runs were begun with this money.
        self.asked = 0

    @classmethod
    def create(cls, path, cap):
        """A new one, with nothing spent. Only somebody who means to allow the money does this."""
        money, path = cls(cap), _real(path)
        money.path, money.id, money._lock = path, uuid.uuid4().hex, _locked(path)
        if money.path.exists():
            money.close()
            raise Broken("there is a ledger already")
        money._set(0, "")
        return money

    @classmethod
    def open(cls, path):
        path = _real(path)
        if not path.is_file():
            raise Broken("there is no ledger")
        lock = _locked(path)
        try:
            _alone(path)
            content = path.read_text(encoding="utf-8")
            data = _read(content)
        except (OSError, ValueError, Broken) as problem:
            os.close(lock)
            raise problem if isinstance(problem, Broken) else Broken("the ledger cannot be read") from None
        money = cls(0)
        money.path, money.id, money._content, money._lock = path, data["id"], content, lock
        money._cap, money._spent, money.closed, money.asked = data["cap"] * 1000, data["spent"], data["closed"], data["asked"]
        return money

    def close(self):
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def begin(self):
        """Counts a run that is begun, so that one that is thrown away later is still seen."""
        self._set(self._spent, self.closed, self.asked + 1)

    def _set(self, spent, closed, asked=None):
        """The file first. If it cannot be written, nothing has happened."""
        asked = self.asked if asked is None else asked
        if self.path is not None:
            if self._lock is None:
                raise Broken("the ledger has been closed")
            if self._content is not None:
                try:
                    _alone(self.path)
                    there = self.path.read_text(encoding="utf-8")
                except (OSError, ValueError):
                    there = None
                if there != self._content:
                    raise Broken("the ledger is gone or changed")
            content = json.dumps({"id": self.id, "cap": self._cap // 1000, "spent": spent, "asked": asked, "closed": closed})
            _write_through(self.path, content)
            self._content = content
        self._spent, self.closed, self.asked = spent, closed, asked

    @property
    def cap(self):
        return self._cap // 1000

    @property
    def spent(self):
        return millionths(self._spent)

    def reserve(self, body, most_output):
        if self.closed:
            raise Stopped(self.closed)
        size = len(body.encode("utf-8"))
        most_input = size + ADDED
        if most_input > MOST_INPUT:
            raise TooLong("a prompt that is too long")
        # Writing to the cache is the dearest way in which a token can go in.
        amount = _whole(most_input * PRICES["write"] + most_output * PRICES["output"])
        if self._spent + amount > self._cap:
            raise Stopped("the cap")
        self._set(self._spent + amount, self.closed)
        return Reservation(max(1, size // BYTES_A_TOKEN), most_input, most_output, amount)

    def settle(self, reservation, usage, before=0, written=""):
        """Puts what was used in the place of what was set aside. Until then, and if this is never called, the whole stays paid.

        `before` is the prompt of the request before this one, and `written` is what can be seen of the reply.
        """
        counts = _counted(usage)
        if counts is None:
            return Settled(millionths(reservation.amount), before)
        prompt = counts["input"] + counts["write"] + counts["read"]
        over = prompt > reservation.most_input or counts["output"] > reservation.most_output
        least_output = max(1, len(written.encode("utf-8")) // BYTES_A_TOKEN)
        if not over and (prompt < max(before, reservation.least_input) or counts["output"] < least_output):
            return Settled(millionths(reservation.amount), before)
        prices = LONG_PRICES if prompt > LONG_ABOVE else PRICES
        amount = _whole(sum(counts[kind] * prices[kind] for kind, _ in COUNTS))
        closed = self.closed
        if over:
            # The bound is wrong or the counter is. Either way nobody knows what the next request costs.
            amount = max(amount, reservation.amount)
            closed = "more was used than can be"
        self._set(self._spent + amount - reservation.amount, closed)
        return Settled(millionths(amount), prompt, prompt, counts["read"])
