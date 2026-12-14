"""The chat providers we can use, all through the OpenAI-compatible API.

A model is named ``provider:model``, for example ``gemini:gemini-3.5-flash``
or ``groq:openai/gpt-oss-120b``. The provider is everything before the first
colon, so model names may contain colons themselves (``ollama:qwen3:8b``).
"""

from dataclasses import dataclass

# Provider -> base URL of its OpenAI-compatible API. "ollama" is filled in from
# OLLAMA_BASE_URL, since it runs wherever the user starts it.
BASE_URLS: dict[str, str] = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "",
}

# Providers that need no API key.
KEYLESS = frozenset({"ollama"})


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"


def parse_model_spec(value: str) -> ModelSpec:
    provider, sep, model = value.partition(":")
    if not sep or not model.strip():
        raise ValueError(f"model {value!r} must look like provider:model")
    if provider not in BASE_URLS:
        raise ValueError(f"unknown model provider {provider!r}; known: {sorted(BASE_URLS)}")
    return ModelSpec(provider, model.strip())
