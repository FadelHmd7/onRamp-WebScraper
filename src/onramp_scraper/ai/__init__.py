"""Every call to a language or embedding model goes through this package.

- ``client.ModelClient`` is the one interface the rest of the code uses:
  ``complete``, ``complete_json`` and ``embed``. Swapping a model is a change of
  configuration (``ANSWER_MODEL``, ``EXTRACT_MODEL``, ``JUDGE_MODEL``,
  ``EMBEDDING_MODEL``), never of code.
- ``chat.OpenAICompatChat`` talks to any OpenAI-compatible chat endpoint
  (Gemini, Groq, OpenRouter, a local Ollama); ``providers`` lists them.
- ``embed.FastEmbedEmbedder`` embeds locally on the CPU.
- ``ledger`` records every call (tokens, cost) in ``model_calls``.
- ``fake`` has deterministic stand-ins for tests: tests never call a real model.

Model work runs only on workers (queued jobs), never inside an API request.
"""
