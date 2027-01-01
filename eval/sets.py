"""A set of cases in a folder, with fingerprints. The recordings and the truth are read apart, so that what plays opens no truth.

    cases.json              {"cases": [{"id": "c001", "meta": …, "truth": …}]}, the fingerprints of the two below
    recordings/c001/        as grader/recording.py reads it
    truth/c001.json         {"kind": "failure", "truth": …}

A case has a number and no other name, so that no file says what happened.
"""

import re

from grader import Broken, strict
from grader.grade import read_case
from grader.recording import fingerprint, load

ID = re.compile("c[0-9]{3}")


def _listed(folder, expected):
    content = (folder / "cases.json").read_bytes()
    if fingerprint(content) != expected:
        raise Broken("cases.json has changed")
    try:
        data = strict.loads(content.decode("utf-8"), 100_000)
    except ValueError as problem:
        raise Broken(f"cases.json: {problem}") from None
    if not isinstance(data, dict) or set(data) != {"cases"} or not isinstance(data["cases"], list) or not data["cases"]:
        raise Broken("cases.json has a list of cases")
    for one in data["cases"]:
        if not isinstance(one, dict) or set(one) != {"id", "meta", "truth"} or not all(isinstance(value, str) for value in one.values()):
            raise Broken("a case has an id and two fingerprints")
        if not ID.fullmatch(one["id"]):
            raise Broken(f"a case has a number and no other name: {one['id'][:20]}")
    if len({one["id"] for one in data["cases"]}) != len(data["cases"]):
        raise Broken("a case is there twice")
    return data["cases"]


def recordings(folder, expected):
    return {one["id"]: load(folder / "recordings" / one["id"], one["meta"]) for one in _listed(folder, expected)}


def truths(folder, expected):
    found = [read_case(one["id"], (folder / "truth" / f"{one['id']}.json").read_bytes(), one["truth"]) for one in _listed(folder, expected)]
    if any(case.kind != "failure" for case in found):
        raise Broken("the loop asks for causes, and not yet for values")
    return found
