"""Chat completions over the OpenAI-compatible HTTP API, with plain httpx.

One small client instead of each provider's SDK: Gemini, Groq, OpenRouter
and Ollama all accept the same ``/chat/completions`` request, so a provider
is just a base URL and a key. Errors become the classes in ``errors``.
"""

import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any, Literal, Protocol, TypedDict

import httpx

from onramp_scraper.ai.errors import (
    ModelError,
    ModelRateLimited,
    ModelRequestError,
    ModelUnavailable,
)


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class ChatResult:
    text: str
    tokens_in: int
    # Everything the provider billed beyond the prompt, hidden "thinking"
    # tokens included (Gemini reports them only in total_tokens).
    tokens_out: int


class ChatModel(Protocol):
    provider: str
    model: str

    def chat(
        self, messages: Sequence[Message], *, json_mode: bool, max_tokens: int | None
    ) -> ChatResult: ...


class OpenAICompatChat:
    def __init__(
        self,
        provider: str,
        model: str,
        base_url: str,
        api_key: str | None,
        *,
        timeout: float = 90.0,
        user_agent: str | None = None,
        transport: httpx.BaseTransport | None = None,
        options: Mapping[str, Any] | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        # Extra request fields for this role, e.g. {"reasoning_effort": "low"}.
        self._options = dict(options or {})
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if user_agent:
            headers["User-Agent"] = user_agent
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout, transport=transport
        )

    def chat(
        self, messages: Sequence[Message], *, json_mode: bool, max_tokens: int | None
    ) -> ChatResult:
        body: dict[str, Any] = {**self._options, "model": self.model, "messages": list(messages)}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        try:
            response = self._http.post("/chat/completions", json=body)
        except httpx.TimeoutException as exc:
            raise ModelUnavailable(f"{self.provider} timed out: {exc}") from exc
        except httpx.TransportError as exc:
            raise ModelUnavailable(f"{self.provider} unreachable: {exc}") from exc
        if response.status_code != 200:
            raise error_for(self.provider, response)
        return parse_result(self.provider, response)


def parse_result(provider: str, response: httpx.Response) -> ChatResult:
    try:
        data = response.json()
        text = data["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ModelUnavailable(f"{provider} sent an unreadable answer: {exc}") from exc
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    total = int(usage.get("total_tokens") or 0)
    return ChatResult(text=text, tokens_in=tokens_in, tokens_out=max(completion, total - tokens_in))


def error_for(provider: str, response: httpx.Response) -> ModelError:
    status = response.status_code
    detail = response.text[:300]
    if status == 429:
        return ModelRateLimited(
            f"{provider} rate limit (429): {detail}", retry_after=retry_after(response)
        )
    if status >= 500 or status == 408:
        return ModelUnavailable(f"{provider} error {status}: {detail}")
    return ModelRequestError(f"{provider} refused the request ({status}): {detail}")


_DURATION = re.compile(r"^(\d+(?:\.\d+)?)s$")


def retry_after(response: httpx.Response) -> float | None:
    """Seconds to wait, from the Retry-After header or Google's RetryInfo."""
    header = response.headers.get("retry-after")
    if header:
        try:
            return max(float(header), 0.0)
        except ValueError:
            try:
                return max(parsedate_to_datetime(header).timestamp() - time.time(), 0.0)
            except (TypeError, ValueError):
                pass
    # Gemini: [{"error": {"details": [{"@type": "...RetryInfo", "retryDelay": "31s"}]}}]
    try:
        body = response.json()
    except (ValueError, json.JSONDecodeError):
        return None
    for item in body if isinstance(body, list) else [body]:
        details = (item.get("error") or {}).get("details") if isinstance(item, dict) else None
        for detail in details or []:
            match = _DURATION.match(str(detail.get("retryDelay", "")))
            if match:
                return float(match.group(1))
    return None
