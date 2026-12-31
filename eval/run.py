"""Plays a set, and grades what was saved.

`play` sees the recordings and no truth. `mark` reads saved runs and grades them. `replay` does the same after it has asked every
recorded tool call again, so that anybody can check the numbers later without a model, without money and without a network.
"""

from agent import loop, tools
from grader import Broken, baselines, score, strict
from grader.grade import grade
from grader.run import read_run

RUNS = 3


def play(model_for, recordings, causes, runbooks, money, saved, runs=RUNS):
    """One file for each run. `model_for` gets the case and the number of the run. After the cap, each run that is left says so."""
    saved.mkdir(parents=True)
    for case, recording in recordings.items():
        for number in range(1, runs + 1):
            text = loop.run(model_for(case, number), recording, causes, runbooks, money, case, number)
            (saved / f"{case}-{number}.json").write_text(text, encoding="utf-8")


def _saved(saved, recordings):
    for path in sorted(saved.iterdir()):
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
