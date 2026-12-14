"""The OpenAI-compatible chat client, against a mocked HTTP transport."""

import json
from collections.abc import Callable

import httpx
import pytest

from onramp_scraper.ai.chat import OpenAICompatChat
from onramp_scraper.ai.errors import ModelRateLimited, ModelRequestError, ModelUnavailable

Handler = Callable[[httpx.Request], httpx.Response]


def make_chat(handler: Handler, api_key: str | None = "secret-key") -> OpenAICompatChat:
    return OpenAICompatChat(
        "gemini",
        "gemini-test",
        "https://example.test/v1/",
        api_key,
        user_agent="onRamp-test",
        transport=httpx.MockTransport(handler),
    )


def ok(content: str, usage: dict[str, int] | None = None) -> httpx.Response:
    return httpx.Response(
        200, json={"choices": [{"message": {"content": content}}], "usage": usage or {}}
    )


def test_sends_an_openai_style_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok('{"a": 1}')

    result = make_chat(handler).chat(
        [{"role": "user", "content": "hi"}], json_mode=True, max_tokens=50
    )
    assert result.text == '{"a": 1}'
    request = seen[0]
    assert str(request.url) == "https://example.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer secret-key"
    assert request.headers["user-agent"] == "onRamp-test"
    body = json.loads(request.content)
    assert body == {
        "model": "gemini-test",
        "messages": [{"role": "user", "content": "hi"}],
        "response_format": {"type": "json_object"},
        "max_tokens": 50,
    }


def test_no_key_sends_no_authorization_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok("fine")

    make_chat(handler, api_key=None).chat([], json_mode=False, max_tokens=None)
    assert "authorization" not in seen[0].headers
    assert "response_format" not in json.loads(seen[0].content)


def test_hidden_thinking_tokens_count_as_output() -> None:
    # Gemini reports thinking only in total_tokens: 22 in, 8 out, 243 total.
    usage = {"prompt_tokens": 22, "completion_tokens": 8, "total_tokens": 243}
    result = make_chat(lambda _: ok("x", usage)).chat([], json_mode=False, max_tokens=None)
    assert (result.tokens_in, result.tokens_out) == (22, 221)


def test_429_is_retryable_with_retry_after_header() -> None:
    chat = make_chat(lambda _: httpx.Response(429, headers={"Retry-After": "7"}, text="slow down"))
    with pytest.raises(ModelRateLimited) as caught:
        chat.chat([], json_mode=False, max_tokens=None)
    assert caught.value.retryable
    assert caught.value.retry_after == 7.0


def test_429_reads_googles_retry_info() -> None:
    body = [
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "31s"}
                ],
            }
        }
    ]
    chat = make_chat(lambda _: httpx.Response(429, json=body))
    with pytest.raises(ModelRateLimited) as caught:
        chat.chat([], json_mode=False, max_tokens=None)
    assert caught.value.retry_after == 31.0


@pytest.mark.parametrize("status", [500, 502, 503, 408])
def test_server_errors_are_retryable(status: int) -> None:
    chat = make_chat(lambda _: httpx.Response(status, text="oops"))
    with pytest.raises(ModelUnavailable) as caught:
        chat.chat([], json_mode=False, max_tokens=None)
    assert caught.value.retryable
    assert not isinstance(caught.value, ModelRateLimited)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_request_errors_are_permanent(status: int) -> None:
    chat = make_chat(lambda _: httpx.Response(status, text="bad"))
    with pytest.raises(ModelRequestError) as caught:
        chat.chat([], json_mode=False, max_tokens=None)
    assert not caught.value.retryable


def test_timeout_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    with pytest.raises(ModelUnavailable):
        make_chat(handler).chat([], json_mode=False, max_tokens=None)


def test_unreadable_answer_is_retryable() -> None:
    chat = make_chat(lambda _: httpx.Response(200, json={"choices": []}))
    with pytest.raises(ModelUnavailable):
        chat.chat([], json_mode=False, max_tokens=None)
