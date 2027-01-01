"""What a folder of runs was made of: one file, written by the harness before the first request, so that one score is of one agent.

The grader takes a folder only if it says this once, and if its runs and the recordings are those that are named there.
"""

import json

from grader import Broken, strict
from grader.recording import fingerprint

NAME = "made-of.json"
# A text each, but for the limits.
KEYS = ("ledger", "model", "set", "view", "prompt", "tools", "causes", "told", "effort", "limits", "code")


def of_set(recordings):
    """The fingerprint of the cases and of all that was recorded of them, in their order."""
    return fingerprint(json.dumps([
        [case, [[one.id, one.at, one.source, one.values] for one in recording.entries], recording.missing, recording.raw]
        for case, recording in recordings.items()], sort_keys=True).encode())


def read(folder):
    found = list(folder.glob("made-of*"))
    if len(found) > 1:
        raise Broken("the folder says twice what it is made of")
    if [path.name for path in found] != [NAME]:
        raise Broken("the folder does not say what it is made of")
    try:
        data = strict.loads(found[0].read_text(encoding="utf-8"), 10_000)
        right = (
            isinstance(data, dict) and set(data) == set(KEYS) and isinstance(data["limits"], dict)
            and all(isinstance(data[name], str) for name in KEYS if name != "limits"))
    except ValueError:
        right = False
    if not right:
        raise Broken(f"{NAME} cannot be read")
    return data
