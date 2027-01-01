"""One try at one failure by one model, written down as grader/run.py reads it.

The loop knows no truth. It gets a recording, the codes of the causes with their sentences, and the name of the case only to write
it down: nothing of that name goes to the model. The history is only ever added to, and what the model wrote goes back as it came.

A request that gets no usable reply ends the run as an error. A reply of another model, or with an end that nobody knows, raises:
all that would follow would be wrong in the same way, and cost money.
"""

import json
import pathlib

from agent import ledger, tools, view
from grader import Broken
from grader.answer import schema
from grader.run import ENDS, TOOLS

PROMPT = (pathlib.Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")
QUESTION = "What was the cause of this failure?"
MOST_REQUESTS, MOST_OUTPUT, EFFORT = 10, 8_000, "medium"
# The mark up to which a request is kept in the cache, for five minutes.
MARK = {"type": "ephemeral"}


class BadReply(Broken):
    """A reply after which no run can be trusted, this one or one that follows."""


class WrongModel(BadReply):
    """Somebody else replied than was asked."""


def first_request(model, causes, runbooks):
    listed = "".join(f"\n- `{code}`: {sentence}" for code, sentence in causes.items())
    return {
        "model": model,
        "max_tokens": MOST_OUTPUT,
        "system": [{"type": "text", "text": PROMPT + listed + "\n", "cache_control": MARK}],
        "tools": tools.DEFINITIONS,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": schema("failure", tuple(causes), tuple(runbooks))}},
        "messages": [{"role": "user", "content": [{"type": "text", "text": QUESTION, "cache_control": MARK}]}],
    }


def _mark(messages):
    """The end of this request is marked, and the end of the one before stays marked, so that what it wrote to the cache is found however
    many blocks came since. Older marks are taken away: a request may carry four, and the prompt has one of them.
    """
    ours = [message["content"][-1] for message in messages if message["role"] == "user"]
    for block in ours[:-2]:
        block.pop("cache_control", None)
    ours[-1]["cache_control"] = MARK


def _of_type(content, kind):
    return [block for block in content if block.get("type") == kind]


def _parts(response):
    """What the loop takes from a reply, or an error: also for a lone half of a pair, which cannot be written down."""
    json.dumps(response, ensure_ascii=False).encode("utf-8")
    said, stop, content = response["model"], response["stop_reason"], response["content"]
    uses = _of_type(content, "tool_use")
    text = "".join(block["text"] for block in _of_type(content, "text"))
    written = text + "".join(json.dumps(use["input"]) for use in uses)
    if not isinstance(said, str) or not isinstance(stop, str) or not all(isinstance(use["name"], str) and isinstance(use["id"], str) for use in uses):
        raise TypeError("a reply in another form")
    return said, stop, content, uses, text, written


def run(model, recording, causes, runbooks, money, case, number, show=view.entry):
    """Returns the run as text."""
    # A recording that cannot be shown is found before anything is paid.
    for one in recording.entries:
        view.entry(one)
    five, request = tools.Tools(recording, number, show), first_request(model.name, causes, runbooks)
    calls, said, sent, cost, prompt, text, stop, stopped = [], [], [], 0, 0, "", "", False
    # Of the reports that were believed.
    tokens = {"prompt": 0, "read": 0, "first": 0}
    new = None
    for asked in range(1, MOST_REQUESTS + 1):
        body = json.dumps(request, ensure_ascii=False)
        try:
            reservation = money.reserve(body, MOST_OUTPUT)
        except ledger.TooLong:
            stop, text = "prompt_too_long", ""
            break
        except ledger.Stopped:
            stopped = True
            break
        # What the model has not had before: all of the first request, and then what the tools showed.
        sent += [body] if new is None else new
        try:
            response = model.create(json.loads(body))
            replied, stop, content, uses, text, written = _parts(response)
        except Exception:
            # Nobody knows what it cost, so what was set aside stays paid.
            cost, stop, text = cost + ledger.millionths(reservation.amount), "error", ""
            break
        settled = money.settle(reservation, response.get("usage"), prompt, written)
        cost, prompt = cost + settled.cost, settled.prompt
        tokens = {"prompt": tokens["prompt"] + settled.counted, "read": tokens["read"] + settled.read, "first": tokens["first"]}
        # The first request is the prompt and the tools, and one question: what the gate of the full run needs to know of them.
        if asked == 1:
            tokens["first"] = settled.counted
        if replied != model.name:
            raise WrongModel(f"another model replied: {replied[:60]}")
        if stop not in ENDS:
            raise BadReply(f"it ended in a way that is not known: {stop[:40]}")
        said.append(replied)
        stopped = bool(money.closed)
        if stop != "tool_use" or stopped:
            # Nothing is run for a reply that was refused or cut off. A tool that does not exist was still tried.
            calls += [five.call(use["name"], use["input"]).record for use in uses if use["name"] not in TOOLS]
            break
        if not uses:
            raise BadReply("a reply that asks for tools and names none")
        results = []
        for use in uses:
            outcome = five.call(use["name"], use["input"])
            if outcome.record:
                calls.append(outcome.record)
            results.append({"type": "tool_result", "tool_use_id": use["id"], "content": outcome.content, "is_error": outcome.error})
        # If this was the last request, the run stays at tool_use: no calls were left.
        if asked < MOST_REQUESTS:
            new = [result["content"] for result in results]
            request["messages"] += [{"role": "assistant", "content": content}, {"role": "user", "content": results}]
            _mark(request["messages"])
    return json.dumps({
        "case": case, "run": number, "model_asked": model.name, "models_said": said, "stop_reason": stop, "stopped": stopped,
        "calls": calls, "sent": sent, "text": text, "cost": cost, "tokens": tokens}, ensure_ascii=False)
