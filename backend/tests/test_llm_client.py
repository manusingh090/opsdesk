import json

import httpx
import pytest
from pydantic import BaseModel

from app.ai import llm
from tests.fake_llm import TIMEOUT, FakeLLM


class Answer(BaseModel):
    word: str


def _ask() -> llm.Outcome[Answer]:
    return llm.chat_json(
        purpose="test", prompt_version="t1", system="s", user="u", schema_name="answer",
        schema={"type": "object"}, parse=Answer.model_validate,
    )


def test_valid_answer_is_used():
    fake = FakeLLM([{"word": "hi"}])
    with llm.use_backend(fake):
        out = _ask()
    assert out.status == "ok" and out.value == Answer(word="hi")
    assert fake.calls[0]["messages"][0] == {"role": "system", "content": "s"}


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        ("not json", "invalid"),
        ("[1, 2]", "invalid"),
        ({"other": 1}, "invalid"),  # fails the schema check
        (TIMEOUT, "timeout"),
        (llm.LlmError("HTTP 500"), "error"),
    ],
)
def test_failures_give_no_value(answer, status):
    with llm.use_backend(FakeLLM([answer])):
        out = _ask()
    assert out.value is None and out.status == status


def test_off_without_key_or_model(monkeypatch):
    monkeypatch.setattr(llm, "_backend", lambda: None)
    out = _ask()
    assert out.status == "off" and out.value is None


def test_embed_checks_the_vector_size():
    class Short(FakeLLM):
        def embed(self, *, model, texts):  # noqa: ANN001, ANN201
            return [[0.1, 0.2]], llm.Usage()

    with llm.use_backend(Short()):
        assert llm.embed(["text"]) is None
    with llm.use_backend(FakeLLM()):
        vectors = llm.embed(["a", "b"])
    assert vectors is not None and len(vectors) == 2 and len(vectors[0]) == llm.EMBED_DIM


# The real OpenRouter class against a stand-in server: what it sends and how it reads answers.


def _router(effort: str, answer: dict, seen: list) -> llm.OpenRouter:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=answer)

    r = llm.OpenRouter("test-key", "https://example.invalid/api/v1", 5, effort)
    r._http = httpx.Client(base_url="https://example.invalid/api/v1", transport=httpx.MockTransport(handle))
    return r


def _chat(r: llm.OpenRouter) -> tuple[str, llm.Usage]:
    return r.chat(model="m", messages=[{"role": "user", "content": "x"}], schema_name="s", schema={}, max_tokens=500)


def test_reasoning_cap_is_sent_only_when_set():
    ok = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
    seen: list = []
    _chat(_router("low", ok, seen))
    _chat(_router("", ok, seen))
    assert seen[0]["reasoning"] == {"effort": "low"}
    assert "reasoning" not in seen[1]
    assert seen[0]["provider"]["data_collection"] == "deny"


def test_thinking_gets_room_on_top_of_the_answer_limit():
    ok = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
    seen: list = []
    _chat(_router("low", ok, seen))
    _chat(_router("", ok, seen))
    assert seen[0]["max_tokens"] == 500 + llm.THINKING_ALLOWANCE
    assert seen[1]["max_tokens"] == 500  # a model that does not think gets the caller's limit as is


def test_answer_cut_off_by_thinking_is_reported_as_such():
    cut = {
        "choices": [{"message": {"content": None}, "finish_reason": "length"}],
        "usage": {"completion_tokens": 2000, "completion_tokens_details": {"reasoning_tokens": 1998}},
    }
    limit = 500 + llm.THINKING_ALLOWANCE
    with pytest.raises(llm.LlmError, match=rf"cut off at the {limit}-token limit \(thinking used 1998\)"):
        _chat(_router("low", cut, []))
    with pytest.raises(llm.LlmError, match=r"cut off at the 500-token limit \(thinking used 0\)"):
        _chat(_router("", {"choices": [{"message": {"content": None}, "finish_reason": "length"}]}, []))


def _limits(monkeypatch, *, spent: float, calls: int, budget: float, limit: int) -> tuple[str, str] | None:
    monkeypatch.setattr(llm, "_override", None)
    monkeypatch.setattr(llm, "_used_today", lambda: (spent, calls))
    monkeypatch.setattr(llm, "get_settings", lambda: type("S", (), {"llm_daily_budget_usd": budget, "llm_daily_call_limit": limit})())
    return llm._stopped_today()


def test_call_limit_stops_free_models_that_never_cost_anything(monkeypatch):
    assert _limits(monkeypatch, spent=0.0, calls=44, budget=2.0, limit=45) is None
    assert _limits(monkeypatch, spent=0.0, calls=45, budget=2.0, limit=45) == ("limit", "daily limit of 45 calls reached")


def test_budget_still_wins_and_zero_means_no_call_limit(monkeypatch):
    assert _limits(monkeypatch, spent=2.0, calls=1, budget=2.0, limit=45) == ("budget", "daily budget spent")
    assert _limits(monkeypatch, spent=0.0, calls=10_000, budget=2.0, limit=0) is None
