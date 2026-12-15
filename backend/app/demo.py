"""Demo reset and check: one command before every demo.

    docker compose exec api python -m app.demo reset   # reseed with history, wait, check
    docker compose exec api python -m app.demo check   # check only
    docker compose exec api python -m app.demo ai      # is the AI provider set up and answering?

Reset wipes the data and reseeds it with 50,000 history tickets, then waits for the
background jobs the script relies on (the SLA monitor's auto-escalation, the proactive
case, the arrival radar's requests, the supplier ladder, the cached agency health). Check
then reads the real API as the ops lead, so it sees exactly what the demo will show, and
prints one line per moment with a hint when something is not ready.
"""

import argparse
import json
import sys
import time
import urllib.request
from collections.abc import Callable
from typing import Any

API = "http://localhost:8000/api"
WAIT_SECONDS = 240
ACCOUNTS = [
    ("Sara Kapoor, ops lead", "lead@opsdesk.demo"),
    ("Aisha Khan, agent (Journeys A, C)", "agent07@opsdesk.demo"),
    ("Rohan Mehta, agent (Journey D)", "agent03@opsdesk.demo"),
    ("Daniel Ortiz, Escalation Manager", "em.global@opsdesk.demo"),
    ("Skyline Travels, agency (Journey A)", "ops@skyline.demo"),
    ("Globetrek Holidays, agency (Journey B)", "desk@globetrek.demo"),
    ("Lotus Trails, agency", "team@lotus.demo"),
]


def _call(path: str, token: str | None = None, body: dict | None = None) -> Any:
    req = urllib.request.Request(  # noqa: S310 (fixed http://localhost URL)
        API + path, data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})},
    )
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (fixed http://localhost URL)
        return json.loads(r.read() or b"null")


def _login(email: str) -> str:
    from app.config import get_settings

    return _call("/auth/login", body={"email": email, "password": get_settings().demo_password})["access_token"]


def _ticket_by_tboh(token: str, tboh: str) -> dict | None:
    items = _call(f"/tickets?view=all&tboh={tboh}", token)["items"]
    return min(items, key=lambda i: i["id"]) if items else None


def checks(lead: str) -> list[tuple[str, Callable[[], tuple[bool, str]]]]:
    """(what the demo shows, check returning (ok, detail)). Each runs against the live API."""

    def escalated() -> tuple[bool, str]:
        items = _call("/tickets?view=escalations", lead)["items"]
        return any(i.get("tboh") == "6610233" for i in items), f"{len(items)} in the escalation queue"

    def proactive() -> tuple[bool, str]:
        items = _call("/tickets?view=open", lead)["items"]
        hit = [i for i in items if i.get("channel") == "proactive"]
        return bool(hit), f"{len(hit)} proactive case(s)"

    def radar() -> tuple[bool, str]:
        rows = _call("/arrivals?hours=24", lead)
        rows = rows["arrivals"] if isinstance(rows, dict) else rows
        high = [r for r in rows if r["level"] == "high"]
        asked = [r for r in high if r.get("reconfirmation")]
        return len(high) >= 5 and len(asked) >= 5, f"{len(high)} high-risk arrivals, {len(asked)} hotels asked"

    def ladder() -> tuple[bool, str]:
        t = _ticket_by_tboh(lead, "5520417")
        if t is None:
            return False, "Journey D ticket missing"
        threads = _call(f"/tickets/{t['id']}", lead).get("side_threads") or []
        people = max((len(th["participants"]) for th in threads), default=0)
        return people >= 2, f"Journey D's supplier thread has {people} recipient(s)"

    def health() -> tuple[bool, str]:
        rows = _call("/accounts/health", lead)["agencies"]
        sky = next((r for r in rows if r["name"].startswith("Skyline")), None)
        if sky is None:
            return False, "Skyline missing"
        ok = sky["level"] == "at_risk" and (sky.get("trend") or {}).get("direction") == "falling"
        return ok, f"Skyline {sky['score']} {sky['level']}"

    def health_header() -> tuple[bool, str]:
        t = _ticket_by_tboh(lead, "4471882")
        h = _call(f"/tickets/{t['id']}", lead).get("agency_health") if t else None
        if not h:
            return False, "header not updated yet"
        return h["level"] == "at_risk", "ticket header shows Agency at risk"

    def promise() -> tuple[bool, str]:
        t = _ticket_by_tboh(lead, "4471882")
        p = _call(f"/tickets/{t['id']}", lead).get("promises") if t else []
        return any(x["status"] == "broken" for x in p or []), "Journey A's “within 48 hours” is broken"

    def insights() -> tuple[bool, str]:
        d = _call("/insights?days=7", lead)
        rising = [t.get("label") for t in d["themes"] if t.get("rising")]
        emerging = [e["label"] for e in d.get("emerging", [])]
        return bool(rising) and "Visa letter" in emerging, f"rising: {', '.join(rising) or 'none'}; emerging: {', '.join(emerging) or 'none'}"

    def learned() -> tuple[bool, str]:
        n = len(_call("/templates/learned", lead)["proposals"])
        return n >= 2, f"{n} learned replies proposed"

    def pilot() -> tuple[bool, str]:
        d = _call("/pilot?days=7", lead)
        return d["verdict"] == "go", f"pilot gate: {d['verdict']}, {d['passing']} of {len(d['gates'])} passing"

    def cost() -> tuple[bool, str]:
        d = _call("/pilot/breach-cost", lead)
        return d["lost"] > 0, f"cost of misses ₹{d['lost'] / 100000:.1f} lakh"

    def group() -> tuple[bool, str]:
        t = _ticket_by_tboh(lead, "7720107")
        g = _call(f"/tickets/{t['id']}/group", lead) if t else None
        if not g:
            return False, "group missing"
        return g["can_reconfirm"] == 2, f"wedding group: {g['counts']['confirmed']} of {g['counts']['rooms']} confirmed"

    return [
        ("Opener: the proactive case (Lotus, still on request)", proactive),
        ("Opener: arrival radar has asked the risky hotels", radar),
        ("Journey A: the broken “48 hours” promise", promise),
        ("Segment 3: Skyline at risk and falling", health),
        ("Segment 3: Skyline tickets say Agency at risk", health_header),
        ("Journey D: Northwind's ticket auto-escalated", escalated),
        ("Journey D: the supplier ladder brought in the escalations desk", ladder),
        ("Journey E: a rising theme and the emerging visa letters", insights),
        ("Extras: learned replies to approve", learned),
        ("Extras: the wedding group with 2 rooms to reconfirm", group),
        ("Close: pilot gate says Go", pilot),
        ("Close: cost of misses", cost),
    ]


def run_checks(wait: int = 0) -> bool:
    """Run every check; with ``wait``, retry the failing ones until they pass or time runs out."""
    lead = _login("lead@opsdesk.demo")
    pending = checks(lead)
    results: dict[str, tuple[bool, str]] = {}
    deadline = time.monotonic() + wait
    while True:
        still = []
        for name, fn in pending:
            try:
                ok, detail = fn()
            except Exception as e:
                ok, detail = False, f"error: {e}"
            results[name] = (ok, detail)
            if not ok:
                still.append((name, fn))
        if not still or time.monotonic() >= deadline:
            break
        print(f"  waiting for {len(still)} background step(s)…", flush=True)
        time.sleep(15)
        pending = still
    for name, _fn in checks(lead):
        ok, detail = results[name]
        print(f"  {'✓' if ok else '✗'} {name}: {detail}")
    return all(ok for ok, _ in results.values())


FALLBACK_HINT = {
    "off": "OPSDESK_LLM_API_KEY or OPSDESK_LLM_MODEL is empty in .env (then: docker compose up -d api)",
    "switched_off": "the AI triage kill switch is off: Automations page, as the lead",
    "timeout": "the provider took too long: try a faster model or raise OPSDESK_LLM_TIMEOUT_SECONDS",
    "invalid": "the model's answer did not fit the schema: pick a model with structured outputs",
    "error": "the provider refused the call: check the key, the model name and the account's credit",
    "budget": "today's OPSDESK_LLM_DAILY_BUDGET_USD is used up",
    "limit": "today's OPSDESK_LLM_DAILY_CALL_LIMIT is used up",
}


def check_ai() -> bool:
    """One real call through the same path intake uses, on a sample complaint."""
    from app.ai import llm, triage

    print(f"Model: {llm.chat_model() if llm.available() else '(none: the AI is off)'}", flush=True)
    started = time.monotonic()
    t = triage.read("Guest refused at check-in",
                    "Our guest Mr Rao was refused at Palm Crescent Resort tonight for booking 4471882. Please help urgently.",
                    switch_on=True)
    secs = time.monotonic() - started
    if t.source != "llm":
        print(f"  ✗ The AI did not answer ({t.fallback}): {FALLBACK_HINT.get(t.fallback or '', 'see the API log')}.")
        print("    Every screen still works without it: the built-in classifier reads emails instead.")
        return False
    print(f"  ✓ Answered in {secs:.1f}s: intent {t.intent} ({t.confidence:.0%}), urgent={t.urgent}, booking {t.booking_refs or 'none'}")
    print(f"    Summary: {t.summary}")
    spent = llm.usage_today()
    print(f"    Today so far: {spent['calls']} calls, ${spent['spent_usd']:.4f} of ${spent['budget_usd']:g} budget")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset and check the OpsDesk demo")
    parser.add_argument("action", choices=("reset", "check", "ai"))
    parser.add_argument("--history", type=int, default=50000)
    args = parser.parse_args()
    if args.action == "ai":
        return 0 if check_ai() else 1
    if args.action == "reset":
        from app.db.seed import reset, seed_if_empty
        from app.db.setup import setup_database

        print("Resetting the demo data…", flush=True)
        setup_database()
        reset()
        seed_if_empty(args.history)
        print(f"Seeded with {args.history:,} history tickets. Waiting for the background jobs (up to {WAIT_SECONDS // 60} minutes)…", flush=True)
        ok = run_checks(wait=WAIT_SECONDS)
    else:
        ok = run_checks()
    print()
    print("Sign in at http://localhost:8080, one account per browser tab (each tab keeps its own sign-in):")
    for who, email in ACCOUNTS:
        print(f"  {email:28} {who}")
    print("Password: OPSDESK_DEMO_PASSWORD from .env.")
    print()
    print("Ready for the demo." if ok else "Not everything is ready: see the ✗ lines above.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
