"""Talks to the language models through OpenRouter, with fallbacks."""
import json
import time
from dataclasses import dataclass, field

import httpx

from app import config

_client = httpx.Client(timeout=45)


class LLMUnavailable(Exception):
    """No model gave a usable reply."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str      # raw JSON text; the agent validates it


@dataclass
class Reply:
    text: str
    tool_calls: list[ToolCall]
    message: dict       # the assistant message, ready to send back next time
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    ms: int = 0
    failures: list[str] = field(default_factory=list)   # models that failed before this one


def _for_model(message, model):
    """Remove our private notes, and reasoning data that belongs to another model."""
    clean = {k: v for k, v in message.items() if not k.startswith("_")}
    if message.get("_model") != model:
        clean.pop("reasoning_details", None)
    return clean


def _ask_one(model, messages, tools):
    response = _client.post(
        config.OPENROUTER_URL,
        headers={"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"},
        json={
            "model": model,
            "messages": [_for_model(m, model) for m in messages],
            "tools": tools,
            "max_tokens": 3000,
            "provider": {"require_parameters": True,
                         "max_price": {"prompt": 0.2, "completion": 1.0}},
        },
    )
    if response.status_code in (401, 402):   # wrong key or no credit: no model can help
        raise LLMUnavailable(f"HTTP {response.status_code}: check the API key and credit")
    if response.status_code != 200:
        raise ValueError(f"HTTP {response.status_code}")
    data = response.json()
    raw = data["choices"][0]["message"]
    calls = [ToolCall(c["id"], c["function"]["name"], c["function"]["arguments"] or "{}")
             for c in raw.get("tool_calls") or []]
    text = (raw.get("content") or "").strip()
    if not calls and not text:
        raise ValueError("empty reply")

    message = {"role": "assistant", "content": text or None, "_model": model}
    if calls:
        message["tool_calls"] = [
            {"id": c.id, "type": "function",
             "function": {"name": c.name, "arguments": c.arguments}} for c in calls]
    if raw.get("reasoning_details"):
        message["reasoning_details"] = raw["reasoning_details"]
    usage = data.get("usage") or {}
    return Reply(text=text, tool_calls=calls, message=message, model=model,
                 tokens_in=usage.get("prompt_tokens") or 0,
                 tokens_out=usage.get("completion_tokens") or 0,
                 cost_usd=float(usage.get("cost") or 0))


def chat(messages, tools, models):
    """Try each model in order until one gives a usable reply."""
    failures = []
    start = time.perf_counter()
    for model in models:
        try:
            reply = _ask_one(model, messages, tools)
        except (httpx.HTTPError, json.JSONDecodeError, ValueError, KeyError, IndexError,
                TypeError) as error:
            failures.append(f"{model}: {type(error).__name__}: {error}")
            continue
        reply.failures = failures
        reply.ms = round((time.perf_counter() - start) * 1000)
        return reply
    raise LLMUnavailable("; ".join(failures) or "no models configured")
