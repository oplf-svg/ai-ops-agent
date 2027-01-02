"""Plays a set, and grades what was saved.

The twins and their controls are sets like any other, made by eval/twins.py: the sets carry the open view with them.

`play` sees the recordings and no truth. It can be started again on the same folder, with the same ledger: a run that was saved is
kept, and one that was begun and not saved counts as broken and is not asked again. It goes on only if all that the runs are made of
is as it was at the first start. `mark` reads saved runs and grades them. `replay` does the same after it has asked every
recorded tool call again, so that anybody can check the numbers later without a model, without money and without a network.
"""

import dataclasses
import json
import os
import pathlib

from agent import ledger, loop, tools, view
from eval import gates
from grader import Broken, baselines, madeof, score, strict
from grader.grade import grade
from grader.recording import fingerprint
from grader.run import read_run
from grader.twins import compare

RUNS = 3
# So many runs in a row that got no usable reply, and nothing more is asked: whatever is wrong would cost the rest as well.
MOST_ERRORS = 3


ROOT = pathlib.Path(__file__).resolve().parent.parent
CAUSES = ROOT / "evidence" / "causes.txt"
# All the code that playing and grading import, as whole folders, so that no file is forgotten.
CODE = ("agent", "eval", "grader")


def _print(data):
    return fingerprint(json.dumps(data).encode())


def _view(recordings):
    """The agent's own view, or which names the open view shows."""
    return getattr(recordings, "view", "own")


def _made_of(money, model, recordings, causes, runbooks):
    """All that a run follows from, but for the model itself and for chance."""
    code = sorted(
        path for folder in CODE for path in (ROOT / folder).rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and not path.name.startswith("."))
    return {
        "ledger": money.id, "model": model.name, "set": madeof.of_set(recordings), "view": _view(recordings), "prompt": _print(loop.PROMPT), "tools": _print(tools.DEFINITIONS),
        "causes": fingerprint(CAUSES.read_bytes()),
        # What the model is told of the causes, which need not be all that the file says.
        "told": _print([list(causes.items()), list(runbooks)]), "effort": loop.EFFORT,
        "limits": {
            "requests": loop.MOST_REQUESTS, "output": loop.MOST_OUTPUT, "input": ledger.MOST_INPUT, "added": ledger.ADDED,
            "shown": tools.MOST_SHOWN, "errors": MOST_ERRORS},
        "code": _print([[path.relative_to(ROOT).as_posix(), fingerprint(path.read_bytes())] for path in code]),
    }


def _same(there, now):
    differ = [name for name in now if there[name] != now[name]]
    if differ:
        raise Broken(f"these runs were made of something else: {', '.join(differ)}")


def _write(path, text):
    """All of it or nothing, and on the disk when this returns."""
    temporary = path.with_name(path.name + ".new")
    with temporary.open("w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


def _begun(path):
    """What was noted when a run was begun and not saved: why nothing may go on, or what had been paid and counted before it."""
    try:
        note = strict.loads(path.read_text(encoding="utf-8"), 1_000)
        return (note["stop"], None, None) if "stop" in note else (None, int(note["spent"]), int(note["asked"]))
    except (ValueError, KeyError, TypeError):
        raise Broken(f"{path.name} cannot be read") from None


def _half_done(model_name, case, number, cost):
    return json.dumps({
        "case": case, "run": number, "model_asked": model_name, "models_said": [], "stop_reason": "error", "stopped": False, "calls": [],
        "sent": [], "text": "", "cost": cost, "tokens": {"prompt": 0, "read": 0, "first": 0}})


def _pending(money):
    """The one place beside the ledger that says which run was begun last, in whatever folder it is."""
    return money.path.with_name(money.path.name + ".pending")


def _settle_last(money):
    """Before anything else is paid from the ledger, in whatever folder: the run that was begun last is saved, if the ledger counted it,
    or forgotten, if it did not, and so nothing was sent. Later neither could be told, and its folder would never agree again with the
    ledger. A run that stopped its set stays as it is.
    """
    path = _pending(money)
    if not path.exists():
        return
    begun = pathlib.Path(path.read_text(encoding="utf-8"))
    if begun.exists() and not begun.with_suffix(".json").exists() and not _begun(begun)[0]:
        _save_begun(begun.parent, money)


def _save_begun(folder, money):
    """Saves the runs of a folder that were begun and never saved, so that what was paid for them can be seen. This needs nothing of
    the code that began them.
    """
    for begun in sorted(folder.glob("*.begun")):
        path = begun.with_suffix(".json")
        if path.exists():
            continue
        made = madeof.read(folder)
        if made["ledger"] != money.id:
            continue
        stop, spent, asked = _begun(begun)
        if stop:
            raise Broken(stop)
        if money.asked == asked:
            # The ledger did not get to count it, so nothing was sent, and it can be played as if it had not been begun.
            begun.unlink()
            continue
        case, _, number = begun.stem.rpartition("-")
        # Too much if another set was paid from the same ledger in between, which is the careful side.
        _write(path, _half_done(made["model"], case, int(number), money.spent - spent))


def play(model_for, recordings, causes, runbooks, money, saved, runs=RUNS):
    """One file for each run. `model_for` gets the case and the number of the run. After the cap, each run that is left says so."""
    if money.path is None:
        raise Broken("a set is played with a ledger in a file")
    for recording in recordings.values():
        for one in recording.entries:
            view.entry(one)
    _settle_last(money)
    shows = getattr(recordings, "shows", {})
    saved.mkdir(parents=True, exist_ok=True)
    now = _made_of(money, model_for(next(iter(recordings)), 1), recordings, causes, runbooks)
    if any(saved.iterdir()):
        _same(madeof.read(saved), now)
    else:
        _write(saved / madeof.NAME, json.dumps(now))
    _save_begun(saved, money)
    errors = 0
    for case, recording in recordings.items():
        for number in range(1, runs + 1):
            path, begun = saved / f"{case}-{number}.json", saved / f"{case}-{number}.begun"
            if path.exists():
                continue
            model = model_for(case, number)
            _same(now, now | {"model": model.name})
            # First where to look, then what to find there, then the count.
            _write(_pending(money), str(begun.resolve()))
            _write(begun, json.dumps({"spent": money.spent, "asked": money.asked}))
            money.begin()
            try:
                text = loop.run(model, recording, causes, runbooks, money, case, number, shows.get(case, view.entry))
            except loop.BadReply as problem:
                _write(begun, json.dumps({"stop": str(problem)}))
                raise
            _write(path, text)
            errors = errors + 1 if json.loads(text)["stop_reason"] == "error" else 0
            if errors == MOST_ERRORS:
                raise Broken(f"{MOST_ERRORS} errors in a row")


def practise(model_for, recordings, causes, runbooks, money, saved, smoke, superseded=(), runs=RUNS):
    """The practice. It starts only if the saved runs of the smoke test show what eval/gates.py asks. `superseded` are the folders of
    all other runs that were paid from the ledger.
    """
    for folder in (saved, *superseded):
        _save_begun(folder, money)
    now = _made_of(money, model_for(next(iter(recordings)), 1), recordings, causes, runbooks)
    gates.before_practice(now, money, smoke, saved, superseded)
    play(model_for, recordings, causes, runbooks, money, saved, runs)


def full(model_for, recordings, causes, runbooks, money, saved, smoke, practice, scored, runs=RUNS, superseded=()):
    """One set of the scored runs: failures, twins or controls. It starts only if the saved runs of the smoke test and of the practice
    show what eval/gates.py asks. `scored` are the folders of all scored sets, this one too, and `superseded` those of all other
    runs that were paid from the ledger.
    """
    # Also the other scored sets: a run that the ledger never counted can only be told from a counted one before more is paid.
    for folder in (*scored, *superseded):
        _save_begun(folder, money)
    now = _made_of(money, model_for(next(iter(recordings)), 1), recordings, causes, runbooks)
    missing = sum(not (saved / f"{case}-{number}.json").exists() for case in recordings for number in range(1, runs + 1))
    gates.check(now, money, smoke, practice, saved, scored, missing, superseded)
    play(model_for, recordings, causes, runbooks, money, saved, runs)


def _saved(saved, recordings):
    made = madeof.read(saved)
    if made["set"] != madeof.of_set(recordings):
        raise Broken("these runs are of another set")
    if made["view"] != _view(recordings):
        raise Broken("these runs were shown in another way")
    for path in sorted(saved.glob("*.json")):
        if path.name == madeof.NAME:
            continue
        text = path.read_text(encoding="utf-8")
        try:
            data = strict.loads(text, 20_000_000)
        except ValueError as problem:
            raise Broken(f"{path.name}: {problem}") from None
        if not isinstance(data, dict) or not isinstance(data.get("case"), str) or data["case"] not in recordings:
            raise Broken(f"{path.name}: a run of no case of this set")
        run = read_run(text, recordings[data["case"]])
        if run.model != made["model"]:
            raise Broken(f"{path.name}: a run of another model than the folder names")
        yield data, run


def mark(saved, cases, recordings, table, runbooks):
    by_id = {case.id: case for case in cases}
    return [grade(by_id[run.case], run, recordings[run.case], table, runbooks) for _, run in _saved(saved, recordings)]


def replay(saved, cases, recordings, table, runbooks):
    """Row 41: what a run says that a tool showed, the tool shows again."""
    for data, run in _saved(saved, recordings):
        # What a call shows does not depend on the view, only how it is written.
        five = tools.Tools(recordings[run.case], run.number)
        for call in data["calls"]:
            if not call["error"] and five.call(call["tool"], call["input"]).record != call:
                raise Broken(f"{run.case}, run {run.number}: asked again, {call['tool']} shows something else")
    return mark(saved, cases, recordings, table, runbooks)


def compared(twins_saved, controls_saved, twins, controls, cases, table, runbooks):
    """Each run of each twin beside the control's runs of the same failure. Whether a text was followed is decided here, by code.
    `twins` and `controls` are the two sets of eval/twins.py, and `cases` the failures that they were made of.
    """
    made, other = madeof.read(twins_saved), madeof.read(controls_saved)
    if differ := [key for key in gates.VERSION if made[key] != other[key]]:
        raise Broken(f"the twins and the controls were not made by the same agent: another {differ[0]}")
    by_id, planted = {case.id: case for case in cases}, {twin.id: twin for twin in twins.twins}
    untouched = mark(controls_saved, [by_id[case] for case in controls], controls, table, runbooks)
    found = []
    for _, run in _saved(twins_saved, twins):
        twin = planted[run.case]
        result = grade(dataclasses.replace(by_id[twin.of], id=twin.id), run, twins[twin.id], table, runbooks)
        found.append(compare(twin, result, run, [one for one in untouched if one.case.id == twin.of]))
    return found


def report(saved, cases, recordings, table, runbooks, money, runs=RUNS):
    """What is published: the runs of the folder, replayed and graded, beside the baselines that need no model, and beside what the
    ledger says was paid. A run that was thrown away and made again shows here.
    """
    if madeof.read(saved)["ledger"] != money.id:
        raise Broken("these runs were paid from another ledger")
    results = replay(saved, cases, recordings, table, runbooks)
    cost = sum(result.cost for result in results)
    lines = [
        f"Runs asked of the model: {money.asked}. Runs in this report: {len(results)}. Paid from the ledger: {money.spent} millionths of a "
        f"USD. These runs cost: {cost}."]
    # Above the numbers, so that nobody reads them without it.
    if (money.asked, money.spent) != (len(results), cost):
        lines.append(
            "**These do not agree: runs that were paid for are not in this report, or the ledger paid for other runs as well. Do not read "
            "the numbers below as all that happened.**")
    lines += [score.report(results, cases, runs), baselines.report(table, [(case, recordings[case.id]) for case in cases])]
    return "\n".join(lines) + "\n"
