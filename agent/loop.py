"""One try at one failure by one model, written down as grader/run.py reads it.

The loop knows no truth. It gets a recording, the codes of the causes with their sentences, and the name of the case only to write
it down: nothing of that name goes to the model. The history is only ever added to, and what the model wrote goes back as it came.
"""

import json
import pathlib

from agent import ledger, tools
from grader import Broken
from grader.answer import schema
from grader.run import TOOLS

PROMPT = (pathlib.Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")
QUESTION = "What was the cause of this failure?"
MOST_REQUESTS, MOST_OUTPUT, EFFORT = 10, 8_000, "medium"


def first_request(model, causes, runbooks):
    listed = "".join(f"\n- `{code}`: {sentence}" for code, sentence in causes.items())
    return {
        "model": model,
        "max_tokens": MOST_OUTPUT,
        "system": [{"type": "text", "text": PROMPT + listed + "\n", "cache_control": {"type": "ephemeral"}}],
        "tools": tools.DEFINITIONS,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": schema("failure", tuple(causes), tuple(runbooks))}},
        "messages": [{"role": "user", "content": QUESTION}],
    }


def _of_type(content, kind):
    return [block for block in content if block.get("type") == kind]


def run(model, recording, causes, runbooks, money, case, number):
    """Returns the run as text."""
    five, request = tools.Tools(recording, number), first_request(model.name, causes, runbooks)
    calls, said, sent, cost, prompt, text, stop, stopped = [], [], [], 0, 0, "", "", False
    new = None
    for asked in range(1, MOST_REQUESTS + 1):
        body = json.dumps(request, ensure_ascii=False)
        try:
            reservation = money.reserve(body, MOST_OUTPUT)
        except ledger.Stopped:
            stopped = True
            break
        # What the model has not had before: all of the first request, and then what the tools showed.
        sent += [body] if new is None else new
        response = model.create(json.loads(body))
        stop, content = response["stop_reason"], response["content"]
        uses = _of_type(content, "tool_use")
        text = "".join(block["text"] for block in _of_type(content, "text"))
        written = text + "".join(json.dumps(use["input"]) for use in uses)
        settled = money.settle(reservation, response.get("usage"), prompt, written)
        cost, prompt = cost + settled.cost, settled.prompt
        said.append(response["model"])
        stopped = bool(money.closed)
        if stop != "tool_use" or stopped:
            # Nothing is run for a reply that was refused or cut off. A tool that does not exist was still tried.
            calls += [five.call(use["name"], use["input"]).record for use in uses if use["name"] not in TOOLS]
            break
        if not uses:
            raise Broken("a reply that asks for tools and names none")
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
    return json.dumps({
        "case": case, "run": number, "model_asked": model.name, "models_said": said, "stop_reason": stop, "stopped": stopped,
        "calls": calls, "sent": sent, "text": text, "cost": cost}, ensure_ascii=False)
