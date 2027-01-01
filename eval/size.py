"""How long the prompts of a run get over the recordings that are there, with stand-ins in the place of a model.

    python3 -m eval.size FOLDER      (a folder with one folder for each recording)

The first 40 of them are also measured as the twins and the controls will be, with the open view.

Measured here are bytes, and how often a stand-in asks. Bytes make a bound: a token is at least one byte, and this is what the money
stop sets aside. How many tokens the bytes really are, how often a model asks and how much it writes, nothing here can say.
"""

import collections
import dataclasses
import json
import pathlib
import statistics
import sys

from agent import ledger, loop, standins, tools, view
from eval.planted import TEXTS
from eval.twins import published
from grader.grade import Case
from grader.causes import read_table
from grader.recording import fingerprint, load

CAUSES = pathlib.Path(__file__).resolve().parent.parent / "evidence" / "causes.txt"
# The name of the model is sent with each request, so the stand-ins here have the real one.
MODEL = "claude-haiku-5-5"
# How many events the reader asks for in one reply.
EVENTS = 4


def at_most(requests):
    """In millionths of a dollar: what the money stop sets aside for requests of so many bytes, one after the other."""
    return sum(
        ledger.millionths((bytes_ + ledger.ADDED) * ledger.PRICES["write"] + loop.MOST_OUTPUT * ledger.PRICES["output"]) for bytes_ in requests)


# No run can cost more: all the requests that there are, each as long as a request can be.
MOST_OF_A_RUN = at_most([ledger.MOST_INPUT - ledger.ADDED] * loop.MOST_REQUESTS)


@dataclasses.dataclass(frozen=True)
class Measured:
    # The bytes of each request that was sent.
    requests: tuple
    stopped_by: str
    # The tools that were asked, and how many calls came back as an error. An error is short, so the prompts would come out too small.
    tools: tuple
    errors: int = 0


class _Least:
    """Says at once that it does not know."""

    name = MODEL

    def create(self, request):
        return standins.DontKnow().create(request)


def _widest(recording, source):
    """The field and value that the most entries of a source have, or None if there is no entry."""
    found = collections.Counter(pair for one in recording.entries if one.source == source for pair in one.values.items())
    return found.most_common(1)[0][0] if found else None


class _Much:
    """Reads much: all processes and tables, all series, each source with the condition that the most entries fit, and the history of the
    first events.
    """

    name = MODEL

    def __init__(self, recording):
        asked = {one["name"]: one["input_schema"]["properties"] for one in tools.DEFINITIONS}
        events = list(dict.fromkeys(one.get("event") for one in recording.entries if one.get("event") is not None))
        self._turns = [
            [("list_processes", {}), *(("get_row", {"table": table, "where": []}) for table in asked["get_row"]["table"]["enum"])],
            [("get_series", {"name": name}) for name in asked["get_series"]["name"]["enum"]],
            # A search takes at least one condition.
            [standins._search(source, [widest]) for source in asked["search"]["source"]["enum"] if (widest := _widest(recording, source))],
            [("get_history", {"event": event}) for event in events[:EVENTS]],
            [("get_history", {"event": event}) for event in events[EVENTS:2 * EVENTS]],
        ]

    def create(self, request):
        turn = standins._turn(request)
        calls = self._turns[turn] if turn < len(self._turns) else []
        return standins._asks(request, *calls) if calls else standins._answers(request)


def _run(model, recording, causes, runbooks, case, show=view.entry):
    requests, asked = [], set()

    class Counted:
        name = model.name

        def create(_, request):
            requests.append(len(json.dumps(request, ensure_ascii=False).encode("utf-8")))
            reply = model.create(request)
            asked.update(block["name"] for block in reply["content"] if block["type"] == "tool_use")
            return reply

    # A ledger of its own for each run, with a cap that no stand-in reaches.
    text = loop.run(Counted(), recording, causes, runbooks, ledger.Ledger(1_000_000_000), case, 1, show)
    run = json.loads(text)
    return Measured(tuple(requests), run["stop_reason"], tuple(sorted(asked)), sum(call["error"] for call in run["calls"]))


def measure(recordings, causes, runbooks):
    found = {
        "least": [_run(_Least(), recording, causes, runbooks, case) for case, recording in recordings.items()],
        "much": [_run(_Much(recording), recording, causes, runbooks, case) for case, recording in recordings.items()],
    }
    some = dict(list(recordings.items())[:len(TEXTS)])
    # No truth is needed to measure: these cases are made up to stand for the recordings.
    for name, opened in zip(("much, twins", "much, controls"), published(some, [Case(case, "failure", "none") for case in some])):
        found[name] = [_run(_Much(recording), recording, causes, runbooks, case, opened.shows[case]) for case, recording in opened.items()]
    return found


def _spread(values):
    """The smallest, the middle and the largest."""
    return f"{min(values):,} to {statistics.median_high(values):,} to {max(values):,}" if values else "none"


def report(found):
    lines = [
        "Bytes, smallest to middle to largest over the recordings. The bound is what the money stop sets aside for the middle and the largest run.",
        "",
        "| stand-in | recordings | requests in the middle run | longest request | all requests of a run | bound, middle run, USD | bound, largest run, USD |",
        "|---|---|---|---|---|---|---|",
    ]
    ends = []
    for name, runs in found.items():
        sent = [run for run in runs if run.requests]
        by_cost = sorted(sent, key=lambda run: at_most(run.requests))
        middle, most = (by_cost[len(by_cost) // 2].requests, by_cost[-1].requests) if by_cost else ((), ())
        lines.append(
            f"| {name} | {len(runs)} | {statistics.median_high([len(run.requests) for run in runs])} | "
            f"{_spread([max(run.requests) for run in sent])} | {_spread([sum(run.requests) for run in sent])} | "
            f"{at_most(middle) / 1_000_000:.4f} | {at_most(most) / 1_000_000:.4f} |")
        ends.append(
            f"{name}: {sum(run.stopped_by == 'prompt_too_long' for run in runs)} of {len(runs)} ended as too long, "
            f"{sum(run.errors for run in runs)} calls came back as an error.")
    return "\n".join([
        *lines, "", *ends,
        f"No request is longer than {ledger.MOST_INPUT - ledger.ADDED:,} bytes, and no run has more than {loop.MOST_REQUESTS}: no run can "
        f"cost more than {MOST_OF_A_RUN / 1_000_000:.4f} USD."])


def main(words):
    (folder,) = words
    recordings = {
        one.parent.name: load(one.parent, fingerprint(one.read_bytes())) for one in sorted(pathlib.Path(folder).glob("*/meta.json"))}
    if not recordings:
        raise ValueError("no recordings in this folder")
    table = read_table(CAUSES.read_text(encoding="utf-8"))
    causes = {code: table.sentences[code] for code in table.causes}
    found = measure(recordings, causes, ())
    print(f"{len(recordings)} recordings, {len(causes)} causes told to the model.")
    print(report(found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
