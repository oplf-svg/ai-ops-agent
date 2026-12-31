"""Tries the table of causes on the recordings that were just made, before any model is asked.

    python -m recorder.check build/recordings sample

After the folder come the words that the recorder got. What they asked for has to be there, each once.
"""

import collections
import json
import os
import pathlib
import sys

from grader import Broken
from grader.causes import read_table
from grader.fields import NONE
from grader.grade import Case, wrong_about
from grader.recording import load
from recorder.causes import CAUSES
from recorder.plan import chosen

TABLE = pathlib.Path(__file__).resolve().parent.parent / "evidence" / "causes.txt"


def made(folder, plan):
    """Pairs of a case and its recording."""
    index = [one for one in json.loads((folder / "index.json").read_text(encoding="utf-8")) if "id" in one]
    there, wanted = collections.Counter((one["cause"], one["seed"]) for one in index), collections.Counter(plan)
    if there != wanted:
        raise Broken(f"not recorded: {sorted((wanted - there).elements())}, nobody asked for: {sorted((there - wanted).elements())}")
    if len({one["id"] for one in index}) != len(index):
        raise Broken("one recording stands for two")
    found = []
    for one in index:
        recording = load(folder / one["id"], one["meta"])
        if not recording.entries:
            raise Broken(f"nothing is in {one['id']}")
        found.append((Case(f"{one['cause']} {one['seed']}", "failure", NONE if CAUSES[one["cause"]].pair else one["cause"]), recording))
    return found


def main(words):
    table, failures = read_table(TABLE.read_text(encoding="utf-8")), made(pathlib.Path(words[0]), chosen(words[1:]))
    problems = wrong_about(table, failures)
    named = sum(case.knowable and case.truth not in table.open for case, _ in failures)
    text = f"The table on {len(failures)} recordings: in {named} exactly the true cause has to be shown, in {len(failures) - named} none. {len(problems)} problems."
    print(text, *problems, sep="\n")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as file:
            file.write("\n\n- ".join([f"### {text}", *problems]) + "\n\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
