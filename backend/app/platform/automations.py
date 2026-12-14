"""Kill switch for every automation that acts on tickets without a human.

An ops lead can pause any of them instantly, without a deploy. Each automation
checks its switch right before it acts; when paused it steps aside, leaves the
work for a person and says so on the ticket's timeline. Every change is recorded
in ``automation_changes`` with who, when and why.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Automation, AutomationChange
from app.db.session import utcnow


@dataclass(frozen=True)
class Spec:
    key: str
    name: str
    does: str
    when_paused: str


SPECS: dict[str, Spec] = {
    s.key: s
    for s in (
        Spec(
            "auto_route", "Auto-routing",
            "Assigns each new ticket to the best-scoring eligible agent.",
            "New tickets wait in Triage for a person to assign. The Auto-route button is disabled.",
        ),
        Spec(
            "auto_link", "Auto-linking",
            "Links a new ticket to earlier tickets on the same booking (TBOH).",
            "Same-booking matches are only suggested; an agent confirms each link.",
        ),
        Spec(
            "sla_escalation", "SLA auto-escalation",
            "Escalates tickets past their travel-clock deadline to an Escalation Manager.",
            "Breached tickets stay flagged red in the queues; nobody is escalated automatically.",
        ),
        Spec(
            "auto_classify", "Intent auto-classification",
            "Sets the intent and theme of new tickets when the agency didn't choose one.",
            "Tickets without a chosen intent arrive marked 'needs a theme' for an agent to set.",
        ),
        Spec(
            "llm_triage", "AI reading (LLM)",
            "Reads each new complaint with the LLM: intent, booking numbers, urgency and a one-line summary.",
            "The built-in classifier reads complaints instead, as before. Nothing is sent to the LLM provider.",
        ),
        Spec(
            "proactive_cases", "Proactive cases",
            "Watches bookings and opens a case before the agency writes: still unconfirmed within 24h of check-in, or cancelled by the supplier.",
            "No cases are opened by OpsDesk itself; problems surface only when an agency gets in touch.",
        ),
        Spec(
            "machine_translation", "Machine translation (LLM)",
            "Translates non-English tickets and agency replies into English for agents, and lets agents send replies in the agency's language.",
            "Nothing is sent to the LLM provider for translation. Languages are still detected and tickets still go to agents who speak them.",
        ),
        Spec(
            "ai_handover", "AI handover summary (LLM)",
            "Writes a short summary on top of the shift handover brief, from the same facts.",
            "The handover brief is still built from OpsDesk's own data; there is just no AI summary. Nothing is sent to the LLM provider.",
        ),
        Spec(
            "archive_closed", "Archive closed cases",
            "Every 6 hours, moves closed cases resolved more than 12 months ago (OPSDESK_ARCHIVE_AFTER_DAYS) to the archive: "
            "a gzipped file per agency and month, indexed and downloadable from the Export page.",
            "Closed cases stay in the live tables however old they are. Nothing is moved or deleted.",
        ),
        Spec(
            "supplier_ladder", "Supplier escalation ladder",
            "When a supplier or hotel does not answer a side conversation in time (1h for P1 up to 8h for P4, at most "
            "1h when check-in is near), adds their next contact (duty desk, then manager) and writes to them.",
            "Silent suppliers are left for the owner to chase by hand. Nothing is added to any thread.",
        ),
        Spec(
            "auto_answer_chasers", "Instant answers to \"any update?\"",
            "When an agency only asks for an update, replies at once with the case's real status (owner, refund stage, "
            "our open promise, how long cases like this take) and alerts the owner. At most once every 4 hours per ticket.",
            "Requests for an update wait for a person, as before. The owner is still alerted.",
        ),
        Spec(
            "ai_case_history", "AI case history (LLM)",
            "Summarises a case's linked tickets and messages for the agent, and lets AI reply drafts read that history.",
            "The case history brief is still built from OpsDesk's own data; there is no AI summary, and AI drafts "
            "read only the current ticket. Nothing from linked tickets is sent to the LLM provider.",
        ),
        Spec(
            "auto_reconfirm", "Automatic reconfirmation",
            "The arrival radar asks the hotel to reconfirm every high-risk arrival in the next 24 hours.",
            "The radar still ranks arrivals; staff ask hotels to reconfirm by hand. Silence 4h before check-in is still chased.",
        ),
        Spec(
            "email_intake", "Email intake",
            "Turns emails to the support mailbox into tickets and replies.",
            "Emails are kept in the Inbox as 'held' and processed when intake is switched back on.",
        ),
    )
}


def is_enabled(db: Session, key: str) -> bool:
    row = db.get(Automation, key)
    return True if row is None else row.enabled


def set_enabled(db: Session, key: str, enabled: bool, *, reason: str, actor_id: int | None, actor_label: str) -> Automation:
    if key not in SPECS:
        raise KeyError(key)
    row = db.get(Automation, key) or Automation(key=key, enabled=True)
    row.enabled = enabled
    row.reason = reason
    row.updated_by_label = actor_label
    row.updated_at = utcnow()
    db.add(row)
    db.add(AutomationChange(key=key, enabled=enabled, reason=reason, actor_id=actor_id, actor_label=actor_label, at=row.updated_at))
    return row


def listing(db: Session) -> list[dict]:
    rows = {r.key: r for r in db.scalars(select(Automation))}
    out = []
    for key, spec in SPECS.items():
        r = rows.get(key)
        out.append(
            {
                "key": key,
                "name": spec.name,
                "does": spec.does,
                "when_paused": spec.when_paused,
                "enabled": True if r is None else r.enabled,
                "reason": r.reason if r else "",
                "updated_by": r.updated_by_label if r else "default",
                "updated_at": r.updated_at if r else None,
            }
        )
    return out


def history(db: Session, limit: int = 30) -> list[dict]:
    rows = db.scalars(select(AutomationChange).order_by(AutomationChange.at.desc(), AutomationChange.id.desc()).limit(limit))
    return [
        {"key": r.key, "name": SPECS[r.key].name if r.key in SPECS else r.key, "enabled": r.enabled,
         "reason": r.reason, "actor": r.actor_label, "at": r.at}
        for r in rows
    ]
