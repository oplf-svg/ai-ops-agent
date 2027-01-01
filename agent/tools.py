"""The five tools. All of them read, and none of them changes anything.

One Tools serves one run. The same call gets the same answer. The id of a search follows from what was asked and from the number of
the run, so asking the recorded calls again gives the same ids.
"""

import base64
import dataclasses
import hashlib
import json

from agent import view
from grader.fields import CONDITIONS, FIELDS, NONE, NUMBER, SEARCH, Unreadable, read_conditions

# So that one answer cannot fill the whole prompt. The count is always of all that fits.
MOST_SHOWN = 40
HISTORY = ("log", "front", "row")


@dataclasses.dataclass(frozen=True)
class Outcome:
    """What the model gets, and what the harness writes down. A search that was made before is not written down twice."""

    content: str
    error: bool
    record: dict | None


def _strict(name, description, /, **properties):
    schema = {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    return {"name": name, "description": description, "strict": True, "input_schema": schema}


def _word(words):
    return {"type": "string", "enum": list(words)}


_TEXT = {"type": "string"}
_WHERE = {"type": "array", "items": {
    "type": "object", "properties": {"field": _word(sorted({field for fields in FIELDS.values() for field in fields})), "value": _TEXT},
    "required": ["field", "value"], "additionalProperties": False}}

DEFINITIONS = [
    _strict(
        "search",
        f"Entries of one source that fit all conditions (1 to {CONDITIONS}), with their count and the sums of their numbers. from and to are "
        'times in milliseconds, or "none" for no limit. The answer has a search id, which a claim about a number or an absence needs.',
        source=_word(FIELDS), where=_WHERE, **{"from": _TEXT, "to": _TEXT}),
    _strict("get_history", "All that the log, the front door and the database say about one event, such as e3.", event=_TEXT),
    _strict("get_row", "Rows of one table as they were at the end. where can be empty.", table=_word(("inbox", "conflicts", "orders", "totals")), where=_WHERE),
    _strict("get_series", "One series of samples: the first, the last, and each one at which the value changed.", name=_word(
        ("waiting", "working", "done", "aside", "database_answers", "waits_for_a_lock", "waits_for_a_standby"))),
    _strict("list_processes", "Each process, how it ended, and whether it still ran."),
]
_NAMES = {one["name"]: tuple(one["input_schema"]["properties"]) for one in DEFINITIONS}


def _given(name, data):
    if not isinstance(data, dict) or set(data) != set(_NAMES[name]):
        raise Unreadable(f"{name} takes exactly these: {', '.join(_NAMES[name]) or 'nothing'}")
    if not all(isinstance(value, list if field == "where" else str) for field, value in data.items()):
        raise Unreadable(f"{name} takes texts, and a list in where")
    return data


def _word_of(field, written):
    """A word of a list, also with capitals: some models write them so. Only letters of ASCII, because others can look like them."""
    return field.read(written.lower() if written.isascii() else written)


def _canonical(source, where):
    """One way to write the conditions, whatever their order and capitals."""
    read_conditions(source, where)
    return sorted(({"field": one["field"].lower(), "value": one["value"]} for one in where), key=lambda one: one["field"])


class Tools:
    def __init__(self, recording, number, show=view.entry):
        # How an entry is shown. Only the twins of eval/twins.py show it in another way, to measure what that wall is worth.
        self._recording, self._number, self._show, self._asked = recording, number, show, set()

    def call(self, name, data):
        if name not in _NAMES:
            return self.refused(name, data, "there is no such tool")
        try:
            found, asked, search = getattr(self, f"_{name}")(_given(name, data))
        except Unreadable as problem:
            return self.refused(name, data, str(problem))
        content = json.dumps(found, sort_keys=True)
        record = {"tool": name, "input": asked, "search": search, "shown": [one["id"] for one in found["shown"]], "error": False}
        if search and search in self._asked:
            return Outcome(content, False, None)
        self._asked.add(search)
        return Outcome(content, False, record)

    def refused(self, name, data, why):
        """An error. What was asked is kept as one text, because the model may have written anything."""
        record = {"tool": str(name), "input": json.dumps(data), "search": "", "shown": [], "error": True}
        return Outcome(json.dumps({"error": why}), True, record)

    def _answer(self, entries, sources):
        shown = [self._show(one) for one in entries[:MOST_SHOWN]]
        return {"shown": shown, "left_out": len(entries) - len(shown), "not_recorded": view.not_recorded(self._recording, sources)}

    def _search(self, data):
        source = data["source"].lower()
        where = _canonical(source, data["where"])
        since, until = (None if data[end] == NONE else NUMBER.read(data[end]) for end in ("from", "to"))
        matching = self._recording.matching(source, read_conditions(source, where))
        found = [one for one in matching if (since is None or one.at >= since) and (until is None or one.at <= until)]
        asked = {"source": source, "where": where, "from": data["from"], "to": data["to"]}
        digest = hashlib.sha256(json.dumps([self._number, asked], sort_keys=True).encode()).digest()
        search = f"{SEARCH}-" + base64.b32encode(digest).decode().lower()[:6]
        sums = {}
        for field in view.SHOWN[source]:
            values = [one.values.get(field) for one in found]
            if FIELDS[source][field] is NUMBER and values and None not in values:
                sums[field] = sum(values)
        return {"search": search, "count": len(found), "sums": sums} | self._answer(found, (source,)), asked, search

    def _get_history(self, data):
        event = FIELDS["log"]["event"].read(data["event"])
        found = [one for one in self._recording.entries if one.source in HISTORY and one.values.get("event") == event]
        return self._answer(found, HISTORY), {"event": event}, ""

    def _get_row(self, data):
        table = _word_of(FIELDS["row"]["table"], data["table"])
        where = _canonical("row", data["where"]) if data["where"] else []
        conditions = read_conditions("row", where) if where else frozenset()
        found = self._recording.matching("row", conditions | {("table", table)})
        return self._answer(found, ("row",)), dict(data), ""

    def _get_series(self, data):
        name = _word_of(FIELDS["series"]["name"], data["name"])
        samples = self._recording.matching("series", frozenset({("name", name)}))
        changes = [
            one for at, one in enumerate(samples)
            if at in (0, len(samples) - 1) or one.values.get("value") != samples[at - 1].values.get("value")]
        return self._answer(changes, ("series",)), dict(data), ""

    def _list_processes(self, data):
        return self._answer(self._recording.matching("process", frozenset()), ("process",)), {}, ""
