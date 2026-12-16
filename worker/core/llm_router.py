"""OpenAI-compatible inference for later module agents. BC owns all persisted results."""

import json
import os
import simplejson
from dataclasses import dataclass
from ipaddress import ip_address
from time import monotonic
from urllib.parse import urlsplit

from openai import OpenAI


@dataclass(frozen=True)
class LLMResult:
    """Keep usage across all tool rounds with the response to support per-job BC auditing."""

    content: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


class LLMRouter:
    """Use the same bounded tool protocol against a cloud or a local model server."""

    def __init__(self):
        self.base_url = os.environ["LLM_BASE_URL"]
        self.model = os.environ["LLM_MODEL"]

    @property
    def mode(self):
        """Report local loopback inference separately from a configured remote endpoint."""
        host = urlsplit(self.base_url).hostname
        if host == "localhost":
            return "LOCAL"
        try:
            local = ip_address(host).is_loopback
        except ValueError:
            local = False
        return "LOCAL" if local else "CLOUD_HYBRID"

    def run(self, messages, tools=(), handlers=None, max_rounds=8):
        """Execute only registered tool handlers and account for each model response.

        A bounded conversation prevents a model/tool loop from consuming an unbounded
        BC job budget. Agents supply validated handlers appropriate to their module.
        """
        started = monotonic()
        history = list(messages)
        handlers = handlers or {}
        advertised = {tool["function"]["name"] for tool in tools}
        if advertised != set(handlers):
            raise ValueError("Tool definitions must match registered handlers.")
        input_tokens = output_tokens = 0
        with OpenAI(base_url=self.base_url, api_key=os.environ["LLM_API_KEY"],
                    timeout=45, max_retries=0) as client:
            for _ in range(max_rounds):
                result = client.chat.completions.create(
                    model=self.model, messages=history, **({"tools": list(tools)} if tools else {})
                )
                if result.usage:
                    input_tokens += result.usage.prompt_tokens
                    output_tokens += result.usage.completion_tokens
                choice = result.choices[0]
                message = choice.message
                if not message.tool_calls:
                    if choice.finish_reason != "stop":
                        raise RuntimeError("Model response ended before completion.")
                    return LLMResult(message.content or "", input_tokens, output_tokens,
                                     round((monotonic() - started) * 1000))
                history.append(message.model_dump(exclude_none=True, include={"role", "content", "tool_calls"}))
                for call in message.tool_calls:
                    if call.function.name not in handlers:
                        raise ValueError("Model requested an unregistered tool.")
                    arguments = json.loads(call.function.arguments)
                    if not isinstance(arguments, dict):
                        raise ValueError("Tool arguments must be a JSON object.")
                    value = handlers[call.function.name](**arguments)
                    history.append({"role": "tool", "tool_call_id": call.id,
                                    "content": simplejson.dumps(value, ensure_ascii=False)})
        raise RuntimeError("Model tool-call round limit reached.")
