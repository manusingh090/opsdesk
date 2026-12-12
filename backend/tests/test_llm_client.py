import pytest
from pydantic import BaseModel

from app.services import llm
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
