"""A stand-in for the LLM provider: scripted answers, no network, records what it was asked."""

import json
from typing import Any

import httpx

from app.services.llm import EMBED_DIM, LlmError, Usage


class FakeLLM:
    record = False  # do not write llm_calls rows (tests run without a database)

    def __init__(self, answers: list[Any] | None = None, vectors: dict[str, list[float]] | None = None) -> None:
        # Each answer: a dict (sent as JSON), a str (sent as-is), or an exception to raise.
        self.answers = list(answers or [])
        self.vectors = vectors or {}
        self.calls: list[dict[str, Any]] = []

    def chat(self, *, model, messages, schema_name, schema, max_tokens):  # noqa: ANN001, ANN201
        self.calls.append({"model": model, "messages": messages, "schema_name": schema_name, "schema": schema})
        if not self.answers:
            raise LlmError("no scripted answer left")
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return (answer if isinstance(answer, str) else json.dumps(answer)), Usage(100, 50, 0.0001)

    def embed(self, *, model, texts):  # noqa: ANN001, ANN201
        self.calls.append({"model": model, "texts": texts})
        out = []
        for t in texts:
            v = self.vectors.get(t)
            if v is None:
                v = [0.0] * EMBED_DIM
                v[hash(t) % EMBED_DIM] = 1.0
            out.append(v)
        return out, Usage(len(texts) * 10, 0, 0.0)


TIMEOUT = httpx.ReadTimeout("slow")
