"""What has to be shown before the full run starts. Read from the runs that were saved of the smoke test and of the practice, and
from the ledger. If something is not shown, the process ends before anything is asked, so that no run ends half way.

There is no way round it but to change this file, and then the runs of the smoke test and the practice are of other code.
"""

from grader import Broken, madeof, strict

# All runs that are meant to be paid from the cap, and what they may cost by the dearest run of the smoke test, in millionths of a
# dollar. The projection is what was paid, and the runs that are left at the price of the dearest run of the practice.
PLANNED = 459
MOST_BY_SMOKE, MOST_PROJECTED = 8_000_000, 9_500_000
# Of the tokens of the prompts of a run, in percent: so many have to be read from the cache, in each run that can tell. The prompt
# with the causes and the tools is marked on its own, so it can be read although the history is not. A run can tell if that alone
# would stay below the second share.
LEAST_READ, CAN_TELL_BELOW = 50, 40
# What has to be as it was when the record was made. The ledger is looked at on its own, and the recordings are others.
VERSION = ("model", "prompt", "tools", "causes", "told", "effort", "limits", "code")


class Refused(SystemExit):
    """The process ends, not with 0, and the reason is the one sentence that is printed."""


def _no(why):
    raise Refused(f"The full run does not start: {why}.")


def _run(text, model):
    """The cost of a run, and what it says of its tokens."""
    data = strict.loads(text, 20_000_000)
    cost, tokens, replies, asked = data["cost"], data["tokens"], data["models_said"], data["model_asked"]
    counts = (cost, tokens["prompt"], tokens["read"], tokens["first"])
    if not isinstance(replies, list) or asked != model or not all(type(count) is int and count >= 0 for count in counts):
        raise ValueError("not a run of this model")
    return cost, len(replies), tokens["first"], tokens["prompt"], tokens["read"]


def _record(folder, name, now, money):
    """The runs of one folder, if they were made as the full run will be, and paid from its ledger."""
    try:
        made = madeof.read(folder)
        runs = [_run(path.read_text(encoding="utf-8"), made["model"]) for path in sorted(folder.glob("*.json")) if path.name != madeof.NAME]
    except (Broken, OSError, ValueError, KeyError, TypeError):
        _no(f"there is no record of the {name} that can be read")
    if not runs:
        _no(f"the record of the {name} has no run")
    differ = [key for key in VERSION if made[key] != now[key]]
    if differ:
        _no(f"the {name} was made with another {differ[0]}")
    if made["ledger"] != money.id:
        _no(f"the {name} was paid from another ledger")
    return runs


def _read_enough(runs, name):
    told = 0
    for _, replies, first, prompt, read in runs:
        if not replies:
            continue
        if not first:
            _no(f"a run of the {name} has no count for its first request")
        if 100 * replies * first < CAN_TELL_BELOW * prompt:
            told += 1
            if 100 * read < LEAST_READ * prompt:
                _no(f"a run of the {name} read only {100 * read // prompt}% of its prompt tokens from the cache, not {LEAST_READ}%")
    if not told:
        _no(f"no run of the {name} is long enough to show that the history is read from the cache")


def check(now, money, smoke, practice, left):
    """`now` is what the full run is made of, and `left` is how many of its runs have not been made."""
    first = _record(smoke, "smoke test", now, money)
    _read_enough(first, "smoke test")
    by_smoke = max(cost for cost, *_ in first) * PLANNED
    if by_smoke > MOST_BY_SMOKE:
        _no(f"by the dearest run of the smoke test, {PLANNED} runs cost {by_smoke / 1_000_000:.2f} USD, more than {MOST_BY_SMOKE / 1_000_000:.2f}")
    second = _record(practice, "practice", now, money)
    _read_enough(second, "practice")
    projected = money.spent + max(cost for cost, *_ in second) * left
    if projected > MOST_PROJECTED:
        _no(f"with the {left} runs that are left, {projected / 1_000_000:.2f} USD would be paid, more than {MOST_PROJECTED / 1_000_000:.2f}")
