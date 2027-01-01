"""What has to be shown before the practice and before the scored runs start. Read from the runs that were saved, and from the
ledger. If something is not shown, the process ends before anything is asked, so that no run ends half way.

Covered: `practise` and `full` in eval/run.py. Not covered: `play` in the same file, which the smoke test is made with and which
asks whatever is given to it, up to the cap of the ledger; and a scored set with larger recordings than the smoke test had, whose
runs cost more than it showed. The aim is to stop an honest mistake, not somebody who edits the files.

Every run that the ledger counts has to be in a folder that is named, with its cost. A run that was begun and never saved is saved
before the gate decides, also if the code has changed: one of the practice by the next `practise`, one of a scored set by the next
`full`, and those in `superseded` by both. One that the ledger never counted is played again. A smoke test is continued with `play`.
Before `play` pays for anything, the run that was begun last from the same ledger is saved or forgotten, in whatever folder it is.
After a change of code the old folder is named in `superseded`, and is no scored set any more. After a reply that stopped a set, its
folder stays stopped, and what that run cost stands in no run: then a new ledger, and a new smoke test and practice. The same if the
folder of an interrupted run was moved or removed before that run was saved.
"""

from grader import Broken, madeof, strict

# All runs that are meant to be paid from the cap, and what they may cost by the dearest run of the smoke test, in millionths of a
# dollar. The projection is what was paid, and the runs that are left at the price of the dearest run of the practice.
PLANNED = 459
# The scored runs, which are all held to one projection although they are played as several sets: 40 failures, their 40 twins and
# the 40 controls of those, 3 runs each.
SCORED = 360
MOST_BY_SMOKE, MOST_PROJECTED = 8_000_000, 9_500_000
# So far below the cap of the ledger the projection stays, if that is lower.
KEPT_FREE = 500_000
# Of the tokens of the prompts, in percent: so many have to be read from the cache, counted together over the runs that can tell.
# The prompt with the causes and the tools is marked on its own, so it can be read although the history is not. A run can tell if
# that alone would stay below the second share, which is lower than the first: so a history that is never read cannot pass.
LEAST_READ, CAN_TELL_BELOW = 50, 40
# What has to be as it was when the record was made. The ledger is looked at on its own, and the recordings are others.
VERSION = ("model", "prompt", "tools", "causes", "told", "effort", "limits", "code")


class Refused(SystemExit):
    """The process ends, not with 0, and the reason is the one sentence that is printed."""


def _no(why):
    raise Refused(f"The run does not start: {why}.")


def _run(text, model):
    """The cost of a run, and what it says of its tokens."""
    data = strict.loads(text, 20_000_000)
    cost, tokens, replies, asked = data["cost"], data["tokens"], data["models_said"], data["model_asked"]
    counts = (cost, tokens["prompt"], tokens["read"], tokens["first"])
    if not isinstance(replies, list) or asked != model or not all(type(count) is int and count >= 0 for count in counts):
        raise ValueError("not a run of this model")
    return cost, len(replies), tokens["first"], tokens["prompt"], tokens["read"]


def _paid(folder, name, money):
    """What one folder says it was made of, and its runs, if they were paid from this ledger."""
    try:
        made = madeof.read(folder)
        runs = [_run(path.read_text(encoding="utf-8"), made["model"]) for path in sorted(folder.glob("*.json")) if path.name != madeof.NAME]
    except (Broken, OSError, ValueError, KeyError, TypeError):
        _no(f"there is no record of the {name} that can be read")
    if not runs:
        _no(f"the record of the {name} has no run")
    if made["ledger"] != money.id:
        _no(f"the {name} was paid from another ledger")
    return made, runs


def _record(folder, name, now, money):
    """The runs of one folder, if they were also made as the next runs will be."""
    made, runs = _paid(folder, name, money)
    differ = [key for key in VERSION if made[key] != now[key]]
    if differ:
        _no(f"the {name} was made with another {differ[0]}")
    return runs


def _place(folder):
    """The same for each spelling of a folder, and for a link to it."""
    try:
        found = folder.stat()
    except FileNotFoundError:
        return folder.resolve()
    return found.st_dev, found.st_ino


def _all_paid(money, folders):
    """The runs of all the folders, each folder once, are the runs that the ledger counts, and cost what it says was paid."""
    runs = []
    for folder in {_place(folder): folder for folder in folders}.values():
        if any(path.name != madeof.NAME for path in folder.glob("*.json")):
            runs += _paid(folder, "paid runs", money)[1]
    asked, spent = len(runs), sum(cost for cost, *_ in runs)
    if (asked, spent) != (money.asked, money.spent):
        _no(
            f"the ledger counts {money.asked} runs and {money.spent} millionths of a USD, and the folders that were named hold {asked} "
            f"runs and {spent}")


def _read_enough(runs, name):
    told, all_read, all_sent = 0, 0, 0
    for _, replies, first, prompt, read in runs:
        if not replies:
            continue
        if not first:
            _no(f"a run of the {name} has no count for its first request")
        if 100 * replies * first < CAN_TELL_BELOW * prompt:
            told, all_read, all_sent = told + 1, all_read + read, all_sent + prompt
    if not told:
        _no(f"no run of the {name} is long enough to show that the history is read from the cache")
    if 100 * all_read < LEAST_READ * all_sent:
        _no(
            f"the runs of the {name} that can tell read only {100 * all_read // all_sent}% of their prompt tokens from the cache, "
            f"not {LEAST_READ}%")


def _left(now, money, saved, scored, missing):
    """How many of all scored runs are still to be made. `scored` are the folders of all scored sets, also of those not begun."""
    folders = {_place(folder): folder for folder in scored}
    if _place(saved) not in folders:
        _no("the folder of this run is not among those of the scored runs")
    made = 0
    for folder in folders.values():
        if any(path.name != madeof.NAME for path in folder.glob("*.json")):
            made += len(_record(folder, "scored runs", now, money))
    left = max(0, SCORED - made)
    if left < missing:
        _no(f"this set has {missing} runs to make, and only {left} of the {SCORED} scored runs are not made")
    return left


def _smoke(now, money, smoke, practice):
    """What the smoke test has to show, before the practice and again before the scored runs."""
    if _place(smoke) == _place(practice):
        _no("the smoke test and the practice are one folder")
    runs = _record(smoke, "smoke test", now, money)
    _read_enough(runs, "smoke test")
    by_smoke = max(cost for cost, *_ in runs) * PLANNED
    if by_smoke > MOST_BY_SMOKE:
        _no(f"by the dearest run of the smoke test, {PLANNED} runs cost {by_smoke / 1_000_000:.2f} USD, more than {MOST_BY_SMOKE / 1_000_000:.2f}")


def before_practice(now, money, smoke, practice, superseded):
    """`superseded` are the folders of all other runs that were paid from this ledger."""
    _smoke(now, money, smoke, practice)
    _all_paid(money, [smoke, practice, *superseded])


def check(now, money, smoke, practice, saved, scored, missing, superseded):
    """`now` is what the full run is made of, and `missing` is how many runs of this set have not been made."""
    _smoke(now, money, smoke, practice)
    second = _record(practice, "practice", now, money)
    _read_enough(second, "practice")
    if {_place(smoke), _place(practice)} & {_place(folder) for folder in scored}:
        _no("the smoke test or the practice is counted as a scored run")
    left = _left(now, money, saved, scored, missing)
    _all_paid(money, [smoke, practice, *scored, *superseded])
    projected = money.spent + max(cost for cost, *_ in second) * left
    most = min(MOST_PROJECTED, money.cap - KEPT_FREE)
    if projected > most:
        _no(
            f"with the {left} scored runs that are left, {projected / 1_000_000:.2f} USD would be paid, more than "
            f"{most / 1_000_000:.2f}")
