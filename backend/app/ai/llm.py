"""The one door to the LLM provider (OpenRouter, an OpenAI-compatible API).

Rules every caller gets for free:
  * Off unless an API key and a model are configured; callers then fall back to rules.
  * Structured output only: the provider must return JSON matching our schema, and the
    caller validates it again. Anything else counts as a failed call, never as an answer.
  * Never call this inside a database transaction: a slow provider would hold locks.
  * Every call is logged to ``llm_calls`` (model, prompt version, tokens, cost, latency,
    outcome), and calls stop for the day once the daily budget or the daily call limit is used up.
  * Only providers that do not keep request data are used (``data_collection: deny``).
"""

import json
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, time as dtime
from typing import Any, Protocol, TypeVar

import httpx
from sqlalchemy import func, select

from app.config import get_settings
from app.db.models import LlmCall
from app.db.session import SYSTEM, session_for, utcnow

log = logging.getLogger(__name__)

T = TypeVar("T")

EMBED_DIM = 1536  # must match the embedding model and the tickets.embedding column
_PROVIDER = {"data_collection": "deny", "require_parameters": True}
# Output tokens added to every chat call when a reasoning effort is set. Each caller's
# max_tokens sizes its answer; a thinking model spends its reasoning from the same limit, and
# even at "low" effort it can use 800+ tokens, which left drafts (900) with no room to answer.
# Only tokens actually used are billed, so the extra room costs nothing unless it is needed.
THINKING_ALLOWANCE = 1500


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class LlmError(Exception):
    """The provider answered with an error or something we cannot read."""


class Backend(Protocol):
    def chat(
        self, *, model: str, messages: list[dict[str, str]], schema_name: str, schema: dict[str, Any], max_tokens: int
    ) -> tuple[str, Usage]: ...

    def embed(self, *, model: str, texts: list[str]) -> tuple[list[list[float]], Usage]: ...


def _usage(body: dict[str, Any]) -> Usage:
    u = body.get("usage") or {}
    return Usage(int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0), float(u.get("cost") or 0.0))


def _reasoning_tokens(body: dict[str, Any]) -> int:
    details = (body.get("usage") or {}).get("completion_tokens_details") or {}
    return int(details.get("reasoning_tokens") or 0)


class OpenRouter:
    def __init__(self, api_key: str, base_url: str, timeout: float, reasoning_effort: str = "") -> None:
        # Thinking models spend output tokens on reasoning first; without a cap they can use the
        # whole max_tokens and return no answer. Empty = do not send (models without thinking
        # would otherwise be filtered out by require_parameters).
        self._reasoning = {"reasoning": {"effort": reasoning_effort}} if reasoning_effort else {}
        self._thinking_allowance = THINKING_ALLOWANCE if reasoning_effort else 0
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            headers={"Authorization": f"Bearer {api_key}", "X-Title": "OpsDesk"},
        )

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        r = self._http.post(path, json=payload)
        if r.status_code >= 400:
            raise LlmError(f"HTTP {r.status_code}: {r.text[:200]}")
        try:
            body = r.json()
        except ValueError as exc:
            raise LlmError("response was not JSON") from exc
        if not isinstance(body, dict) or body.get("error"):
            raise LlmError(f"provider error: {str(body.get('error') if isinstance(body, dict) else body)[:200]}")
        return body

    def chat(self, *, model, messages, schema_name, schema, max_tokens):  # noqa: ANN001, ANN201
        limit = max_tokens + self._thinking_allowance  # the answer's room plus room to think
        body = self._post(
            "/chat/completions",
            {
                "model": model,
                "messages": messages,
                "temperature": 0,
                "max_tokens": limit,
                "response_format": {"type": "json_schema", "json_schema": {"name": schema_name, "strict": True, "schema": schema}},
                "provider": _PROVIDER,
                **self._reasoning,
            },
        )
        try:
            choice = body["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LlmError("no message in the response") from exc
        if choice.get("finish_reason") == "length":
            raise LlmError(f"answer cut off at the {limit}-token limit (thinking used {_reasoning_tokens(body)})")
        if not isinstance(content, str):
            raise LlmError("message content was not text")
        return content, _usage(body)

    def embed(self, *, model, texts):  # noqa: ANN001, ANN201
        body = self._post("/embeddings", {"model": model, "input": texts, "provider": {"data_collection": "deny"}})
        try:
            rows = sorted(body["data"], key=lambda d: d["index"])
            vectors = [[float(x) for x in d["embedding"]] for d in rows]
        except (KeyError, TypeError, ValueError) as exc:
            raise LlmError("no embeddings in the response") from exc
        return vectors, _usage(body)


_override: Backend | None = None
_default: Backend | None = None


@contextmanager
def use_backend(backend: Backend) -> Iterator[None]:
    """Tests: route every call to ``backend`` (a fake), as if the LLM were configured."""
    global _override
    previous, _override = _override, backend
    try:
        yield
    finally:
        _override = previous


def _backend() -> Backend | None:
    global _default
    if _override is not None:
        return _override
    s = get_settings()
    if not s.llm_enabled:
        return None
    if _default is None:
        _default = OpenRouter(s.llm_api_key, s.llm_base_url, s.llm_timeout_seconds, s.llm_reasoning_effort)
    return _default


def available() -> bool:
    return _backend() is not None


def chat_model() -> str:
    return get_settings().llm_model or "fake"


_STOPPED = ("budget", "limit")  # calls refused before reaching the provider


def _used_today() -> tuple[float, int]:
    """Spend and number of calls that reached the provider since UTC midnight."""
    start = datetime.combine(utcnow().date(), dtime.min, tzinfo=utcnow().tzinfo)
    with session_for(SYSTEM) as db:
        spent, calls = db.execute(
            select(func.coalesce(func.sum(LlmCall.cost_usd), 0.0), func.count())
            .where(LlmCall.at >= start, LlmCall.outcome.not_in(_STOPPED))
        ).one()
    return float(spent or 0.0), int(calls)


def _stopped_today() -> tuple[str, str] | None:
    """(status, reason) once today's budget or call limit is used up. The call limit matters
    for free models, which report no cost, so the budget alone would never stop them."""
    if _override is not None:  # fakes cost nothing and must not need a database
        return None
    s = get_settings()
    spent, calls = _used_today()
    if spent >= s.llm_daily_budget_usd:
        return "budget", "daily budget spent"
    if s.llm_daily_call_limit and calls >= s.llm_daily_call_limit:
        return "limit", f"daily limit of {s.llm_daily_call_limit} calls reached"
    return None


def _record(purpose: str, model: str, prompt_version: str, outcome: str, error: str, usage: Usage, started: float) -> None:
    if _override is not None and not getattr(_override, "record", False):
        return
    row = LlmCall(
        at=utcnow(), purpose=purpose, model=model[:120], prompt_version=prompt_version, outcome=outcome, error=error[:300],
        input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, cost_usd=usage.cost_usd,
        latency_ms=int((time.monotonic() - started) * 1000),
    )
    try:
        with session_for(SYSTEM) as db:
            db.add(row)
            db.commit()
    except Exception:  # the call log must never break the work it describes
        log.exception("could not record the LLM call")


@dataclass(frozen=True)
class Outcome[R]:
    value: R | None
    status: str  # ok | invalid | error | timeout | budget | limit | off
    model: str
    error: str = ""


def chat_json(
    *,
    purpose: str,
    prompt_version: str,
    system: str,
    user: str,
    schema_name: str,
    schema: dict[str, Any],
    parse: Callable[[dict[str, Any]], T],
    max_tokens: int = 600,
) -> Outcome[T]:
    """Ask for JSON matching ``schema``; ``parse`` validates it (raise ValueError to reject)."""
    backend = _backend()
    model = chat_model()
    if backend is None:
        return Outcome(None, "off", model)
    started = time.monotonic()
    if stop := _stopped_today():
        _record(purpose, model, prompt_version, stop[0], stop[1], Usage(), started)
        return Outcome(None, stop[0], model, stop[1])
    usage = Usage()
    try:
        content, usage = backend.chat(
            model=model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            schema_name=schema_name,
            schema=schema,
            max_tokens=max_tokens,
        )
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        value = parse(data)
    except httpx.TimeoutException:
        _record(purpose, model, prompt_version, "timeout", "provider timed out", usage, started)
        return Outcome(None, "timeout", model, "provider timed out")
    except (LlmError, httpx.HTTPError) as exc:
        _record(purpose, model, prompt_version, "error", str(exc), usage, started)
        return Outcome(None, "error", model, str(exc)[:200])
    except ValueError as exc:  # bad JSON or failed validation (pydantic's ValidationError is a ValueError)
        _record(purpose, model, prompt_version, "invalid", str(exc), usage, started)
        return Outcome(None, "invalid", model, "answer did not match the expected shape")
    _record(purpose, model, prompt_version, "ok", "", usage, started)
    return Outcome(value, "ok", model)


def embed(texts: list[str]) -> list[list[float]] | None:
    """One vector per text, or None if embeddings are off or the call failed."""
    backend = _backend()
    model = get_settings().llm_embed_model
    if backend is None or not texts:
        return None
    started = time.monotonic()
    if stop := _stopped_today():
        _record("embed", model, "", stop[0], stop[1], Usage(), started)
        return None
    usage = Usage()
    try:
        vectors, usage = backend.embed(model=model, texts=[t[:8000] for t in texts])
        if len(vectors) != len(texts) or any(len(v) != EMBED_DIM for v in vectors):
            raise ValueError(f"expected {len(texts)} vectors of {EMBED_DIM} numbers")
    except httpx.TimeoutException:
        _record("embed", model, "", "timeout", "provider timed out", usage, started)
        return None
    except (LlmError, httpx.HTTPError) as exc:
        _record("embed", model, "", "error", str(exc), usage, started)
        return None
    except ValueError as exc:
        _record("embed", model, "", "invalid", str(exc), usage, started)
        return None
    _record("embed", model, "", "ok", "", usage, started)
    return vectors


def usage_today() -> dict[str, Any]:
    """Counts and spend since UTC midnight, for the Automations page."""
    start = datetime.combine(utcnow().date(), dtime.min, tzinfo=utcnow().tzinfo)
    s = get_settings()
    with session_for(SYSTEM) as db:
        rows = db.execute(
            select(LlmCall.purpose, LlmCall.outcome, func.count(), func.coalesce(func.sum(LlmCall.cost_usd), 0.0), func.avg(LlmCall.latency_ms))
            .where(LlmCall.at >= start)
            .group_by(LlmCall.purpose, LlmCall.outcome)
        ).all()
    calls = sum(r[2] for r in rows)
    ok = sum(r[2] for r in rows if r[1] == "ok")
    spent = float(sum(r[3] for r in rows))
    lat = [(r[4] or 0) * r[2] for r in rows]
    return {
        "configured": s.llm_enabled,
        "model": s.llm_model or None,
        "embed_model": s.llm_embed_model,
        "calls": calls,
        "ok": ok,
        "failed": calls - ok,
        "spent_usd": round(spent, 4),
        "budget_usd": s.llm_daily_budget_usd,
        "call_limit": s.llm_daily_call_limit or None,
        "avg_latency_ms": int(sum(lat) / calls) if calls else None,
        "by_purpose": {p: sum(r[2] for r in rows if r[0] == p) for p in sorted({r[0] for r in rows})},
    }
