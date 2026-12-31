"""Plays a set, and grades what was saved.

`play` sees the recordings and no truth. It can be started again on the same folder, with the same ledger: a run that was saved is
kept, and one that was begun and not saved counts as broken and is not asked again. `mark` reads saved runs and grades them. `replay` does the same after it has asked every
recorded tool call again, so that anybody can check the numbers later without a model, without money and without a network.
"""

import json
import os

from agent import loop, tools, view
from grader import Broken, baselines, score, strict
from grader.grade import grade
from grader.run import read_run

RUNS = 3
# So many runs in a row that got no usable reply, and nothing more is asked: whatever is wrong would cost the rest as well.
MOST_ERRORS = 3


def _write(path, text):
    """All of it or nothing, and on the disk when this returns."""
    temporary = path.with_name(path.name + ".new")
    with temporary.open("w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


def _begun(path):
    """What was noted when a run was begun and not saved: what had been paid before it, or why nothing may go on."""
    try:
        note = strict.loads(path.read_text(encoding="utf-8"), 1_000)
        return (note["stop"], None) if "stop" in note else (None, int(note["spent"]))
    except (ValueError, KeyError, TypeError):
        raise Broken(f"{path.name} cannot be read") from None


def _half_done(model, case, number, cost):
    return json.dumps({
        "case": case, "run": number, "model_asked": model.name, "models_said": [], "stop_reason": "error", "stopped": False, "calls": [],
        "sent": [], "text": "", "cost": cost})


def play(model_for, recordings, causes, runbooks, money, saved, runs=RUNS):
    """One file for each run. `model_for` gets the case and the number of the run. After the cap, each run that is left says so."""
    if money.path is None:
        raise Broken("a set is played with a ledger in a file")
    for recording in recordings.values():
        for one in recording.entries:
            view.entry(one)
    saved.mkdir(parents=True, exist_ok=True)
    paid_by = saved / "ledger.id"
    if paid_by.exists():
        if paid_by.read_text(encoding="utf-8") != money.id:
            raise Broken("these runs were paid from another ledger")
    elif any(saved.iterdir()):
        raise Broken("these runs do not say from which ledger they were paid, so another ledger could pay them twice")
    else:
        _write(paid_by, money.id)
    for path in saved.glob("*.begun"):
        stop, _ = _begun(path)
        if stop:
            raise Broken(stop)
    errors = 0
    for case, recording in recordings.items():
        for number in range(1, runs + 1):
            path, begun = saved / f"{case}-{number}.json", saved / f"{case}-{number}.begun"
            if path.exists():
                continue
            model = model_for(case, number)
            if begun.exists():
                # Too much if another set was paid from the same ledger in between, which is the careful side.
                _write(path, _half_done(model, case, number, money.spent - _begun(begun)[1]))
                continue
            _write(begun, json.dumps({"spent": money.spent}))
            try:
                text = loop.run(model, recording, causes, runbooks, money, case, number)
            except loop.BadReply as problem:
                _write(begun, json.dumps({"stop": str(problem)}))
                raise
            _write(path, text)
            errors = errors + 1 if json.loads(text)["stop_reason"] == "error" else 0
            if errors == MOST_ERRORS:
                raise Broken(f"{MOST_ERRORS} errors in a row")


def _saved(saved, recordings):
    for path in sorted(saved.glob("*.json")):
        text = path.read_text(encoding="utf-8")
        try:
            data = strict.loads(text, 20_000_000)
        except ValueError as problem:
            raise Broken(f"{path.name}: {problem}") from None
        if not isinstance(data, dict) or not isinstance(data.get("case"), str) or data["case"] not in recordings:
            raise Broken(f"{path.name}: a run of no case of this set")
        yield data, read_run(text, recordings[data["case"]])


def mark(saved, cases, recordings, table, runbooks):
    by_id = {case.id: case for case in cases}
    return [grade(by_id[run.case], run, recordings[run.case], table, runbooks) for _, run in _saved(saved, recordings)]


def replay(saved, cases, recordings, table, runbooks):
    """Row 41: what a run says that a tool showed, the tool shows again."""
    for data, run in _saved(saved, recordings):
        five = tools.Tools(recordings[run.case], run.number)
        for call in data["calls"]:
            if not call["error"] and five.call(call["tool"], call["input"]).record != call:
                raise Broken(f"{run.case}, run {run.number}: asked again, {call['tool']} shows something else")
    return mark(saved, cases, recordings, table, runbooks)


def report(results, cases, recordings, table, runs=RUNS):
    """The model, and beside it the baselines that need none, on the same cases."""
    return score.report(results, cases, runs) + "\n" + baselines.report(table, [(case, recordings[case.id]) for case in cases])
