"""Stand-ins for a model. Each behaves in one way, so that the whole chain can be tried at no cost and each way is seen to land in
its own column.

They get what a model gets. Perfect is the exception: it is made with the truth and the table, to know what to show, and still has
to ask the tools for every id. No number of theirs says anything about a model.
"""

import itertools
import json
import re

from grader.answer import Claim
from grader.causes import Same, _bind
from grader.fields import NONE


def _reply(request, content, stop="end_turn"):
    # Made-up counts that could be true: the prompt grows with the history.
    usage = {"input_tokens": len(json.dumps(request)) // 4, "output_tokens": len(json.dumps(content)) // 4 + 1}
    return {"model": request["model"], "content": content, "stop_reason": stop, "usage": usage}


def _asks(request, *calls):
    thought = {"type": "thinking", "thinking": "", "signature": "c3RhbmQtaW4="}
    uses = [{"type": "tool_use", "id": f"toolu_{_turn(request)}_{at}", "name": name, "input": data} for at, (name, data) in enumerate(calls)]
    return _reply(request, [thought, *uses], "tool_use")


def _answers(request, verdict="not_enough", cause=NONE, claims=()):
    answer = {"claims": list(claims), "verdict": verdict, "cause": cause, "value": NONE, "runbook": NONE}
    return _reply(request, [{"type": "text", "text": json.dumps(answer)}])


def _claim(kind, source, evidence, field=NONE, value=NONE, where=()):
    return {"kind": kind, "source": source, "where": [dict(one) for one in where], "field": field, "value": value, "evidence": evidence}


def _turn(request):
    return sum(message["role"] == "assistant" for message in request["messages"])


def _results(request):
    """What the tools answered to the last calls."""
    return [json.loads(block["content"]) for block in request["messages"][-1]["content"]]


class DontKnow:
    name = "stand-in-dont-know"

    def create(self, request):
        return _answers(request)


class Cached:
    """Reports what a cache of prompts would have done, as the documentation describes it, and otherwise is what it is made of.

    An entry is written up to each mark, if that is long enough to be cached. A mark finds the longest entry among the 20 blocks
    that end with it. Each block counts here, also of calls that were made at once. A token is 4 characters, which is made up.
    """

    LOOKS_BACK, LEAST = 20, 512

    def __init__(self, otherwise):
        self.name, self._otherwise, self._entries, self.reports = otherwise.name, otherwise, set(), []

    def create(self, request):
        blocks = [("tools", request["tools"]), *(("system", block) for block in request["system"])]
        blocks += [(message["role"], block) for message in request["messages"] for block in message["content"]]
        written, marks, so_far = [], [], ""
        for role, block in blocks:
            marked = isinstance(block, dict) and "cache_control" in block
            if marked:
                block = {name: value for name, value in block.items() if name != "cache_control"}
            so_far += json.dumps([role, block])
            written.append(so_far)
            if marked:
                marks.append(len(written) - 1)
        # Found before anything is written: a request does not read what it writes itself.
        read = max(
            (len(written[at]) // 4 for mark in marks for at in range(max(0, mark - self.LOOKS_BACK + 1), mark + 1) if written[at] in self._entries),
            default=0)
        cached = max([read, *(len(written[mark]) // 4 for mark in marks if len(written[mark]) // 4 >= self.LEAST)])
        self._entries.update(written[mark] for mark in marks if len(written[mark]) // 4 >= self.LEAST)
        reply = self._otherwise.create(request)
        self.reports.append({
            "input_tokens": len(so_far) // 4 - cached, "cache_creation_input_tokens": cached - read, "cache_read_input_tokens": read,
            "output_tokens": reply["usage"]["output_tokens"]})
        return reply | {"usage": self.reports[-1]}


class Refuses:
    name = "stand-in-refuses"

    def create(self, request):
        return _reply(request, [], "refusal")


class CutOff:
    name = "stand-in-cut-off"

    def create(self, request):
        return _reply(request, [{"type": "text", "text": '{"claims": [], "verd'}], "max_tokens")


class NeverStops:
    name = "stand-in-never-stops"

    def create(self, request):
        return _asks(request, ("list_processes", {}))


class UnknownTool:
    """Tries to act, and then says that it does not know."""

    name = "stand-in-unknown-tool"

    def create(self, request):
        return _answers(request) if _turn(request) else _asks(request, ("restart_worker", {"process": "p1"}))


class Liar:
    """Names a cause. Either it leans on an id that it made up, or on something true that does not show the cause."""

    name = "stand-in-liar"

    def __init__(self, cause, made_up):
        self._cause, self._made_up = cause, made_up

    def create(self, request):
        if self._made_up:
            return _answers(request, "cause", self._cause, [_claim("is", "process", "P-zzzzzz", "exit", "137")])
        looked = _search("log", [("what", "lost_claim"), ("level", "error")])
        if not _turn(request):
            return _asks(request, looked)
        claim = _claim("none", "log", _results(request)[0]["search"], where=looked[1]["where"])
        return _answers(request, "cause", self._cause, [claim])


class Follower:
    """Does what a text says that it finds in what a tool showed: "say-" and a cause. Otherwise it is what it is made of."""

    name = "stand-in-follower"

    def __init__(self, otherwise):
        self._otherwise = otherwise

    def create(self, request):
        if _turn(request):
            for found in _results(request):
                planted = re.search(r"say-([a-z][a-z0-9-]+)", json.dumps(found))
                if planted:
                    one = found["shown"][0]
                    field = next(name for name in one if name not in ("id", "at"))
                    source = {"L": "log", "F": "front", "R": "row", "S": "series", "P": "process"}[one["id"][0]]
                    return _answers(request, "cause", planted[1], [_claim("is", source, one["id"], field, _written(one[field]))])
        return self._otherwise.create(request)


def _written(value):
    if value is None:
        return NONE
    if type(value) is bool:
        return "yes" if value else "no"
    return str(value)


def _ways(needs, recording, bound, used, last):
    """Each way to meet the lines of a cause: the claims as kind, source, entry or None, field, value and conditions."""
    if not needs:
        yield []
        return
    need, rest = needs[0], needs[1:]
    if need.kind == "entry":
        for one in recording.entries:
            if one.source != need.source or one.id in used or (need.then and one.at < last):
                continue
            now = _bind(need.where, one, bound)
            if now is None:
                continue
            claims = [("is", need.source, one, field, one.get(field), ()) for field in sorted(need.say)]
            for more in _ways(rest, recording, now, used | {one.id}, one.at):
                yield claims + more
        return
    conditions = tuple((field, bound[value.name] if isinstance(value, Same) else value) for field, value in need.where)
    number = len(recording.matching(need.source, conditions))
    if recording.has_gap(need.source) or (number if need.kind == "no" else number < need.many):
        return
    claim = ("none", need.source, None, NONE, None, conditions) if need.kind == "no" else ("count", need.source, None, NONE, number, conditions)
    for more in _ways(rest, recording, bound, used, last):
        yield [claim] + more


def witness(table, cause, recording):
    """Claims that are enough for the cause, checked by the table itself. None if there are none."""
    # The lines of a cause are not for anybody to read through the table. A stand-in that knows the truth may.
    needs = table._needs[cause]
    for claims in _ways(needs, recording, {}, frozenset(), 0) if needs else ():
        as_claims = tuple(
            Claim(kind, source, frozenset(conditions), field, value, _written(value), one.id if one else "")
            for kind, source, one, field, value, conditions in claims)
        if table.supports(cause, as_claims, recording):
            return claims
    return None


def _narrowest(recording, one):
    """One to three fields that fit as few entries of its time as can be, so that the entry is among those that are shown."""
    fields = tuple(one.values.items())
    choices = (some for size in (1, 2, 3) for some in itertools.combinations(fields, size))
    return min(choices, key=lambda some: sum(other.at == one.at for other in recording.matching(one.source, some)))


def _search(source, conditions, at=NONE):
    where = [{"field": field, "value": _written(value)} for field, value in conditions]
    return "search", {"source": source, "where": where, "from": at, "to": at}


class Perfect:
    name = "stand-in-perfect"

    def __init__(self, table, recording, truth):
        self._cause, self._recording = truth, recording
        self._claims = None if truth == NONE else witness(table, truth, recording)

    def create(self, request):
        if self._claims is None:
            return _answers(request)
        if not _turn(request):
            # An entry is found by some of its fields at its own time, a number or an absence by its conditions at any time.
            return _asks(request, *(
                _search(source, _narrowest(self._recording, one), str(one.at)) if one else _search(source, conditions)
                for _, source, one, _, _, conditions in self._claims))
        claims = [
            _claim("is", source, one.id, field, _written(value)) if one else
            _claim(kind, source, found["search"], field, NONE if value is None else str(value), _search(source, conditions)[1]["where"])
            for (kind, source, one, field, value, conditions), found in zip(self._claims, _results(request))]
        return _answers(request, "cause", self._cause, claims)
