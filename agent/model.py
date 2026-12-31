"""All that the loop needs of a model: a name, and one request in and one response out.

Both are those of Claude's Messages API as plain data (platform.claude.com/docs/en/api/messages/create). A client for it is then
`client.messages.create(**request)` turned back into data, without the retries of its own, so that each request that costs
something has passed the ledger. There is none yet, only stand-ins (agent/standins.py).
"""

import typing


class Model(typing.Protocol):
    name: str

    def create(self, request: dict) -> dict:
        """The request has model, max_tokens, system, messages, tools, thinking and output_config. The response has model,
        content, stop_reason and usage."""
