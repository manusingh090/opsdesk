"""Background jobs that run inside the API process, started and stopped by main.lifespan.

Each job is a plain function run in a thread on a fixed interval. A failing run is
logged and retried on the next tick; it never stops the loop.

- SLA monitor: auto-escalates tickets past their travel-clock deadline, alerts owners
  of tickets that just became at risk, and purges expired idempotency keys and alerts
  older than 30 days.
- Reading monitor: finishes reading that a crash or restart left half-done (emails
  still "reading", portal tickets still unread). Safe on every API instance: each
  item is decided under a row lock and checked again first.
- Ticket setup monitor: every 60s, links, sets the deadline for, routes and reads tickets
  that were saved but whose setup failed (tickets/pipeline.py). Safe on every API instance
  (each ticket is locked and checked again first).
- IMAP poller: reads the support mailbox (only when OPSDESK_IMAP_* is set).
- Reminders: every 30s, turns due "remind me" reminders into alerts and timeline
  entries (platform/reminders.py). Safe on every API instance (SKIP LOCKED).
- Embeddings: every 60s, embeds new tickets for "similar tickets" (ai/similar.py), only
  when the LLM is configured. Safe on every API instance (SKIP LOCKED).
- Proactive watch: every 60s, opens a case for a booking still unconfirmed within 24h of
  check-in or cancelled by the supplier, before the agency writes (tickets/proactive.py).
  Safe on every API instance (one case per booking and rule, claimed by a unique row).
- Outbox: emails staff replies to agencies (mail/outbox.py). Runs in every send mode,
  so with sending off it marks waiting emails "not sent" instead of leaving them queued.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.ai import similar, ticket_reading, translate
from app.config import Settings
from app.mail import intake, outbox
from app.mail.imap_poller import ImapPoller
from app.platform import alerts, archive, reminders, webhooks
from app.tickets import arrivals, pipeline, planb, proactive, promises, supplier_ladder, surveys
from app.tickets.escalation import sweep_breaches
from app.tickets.idempotency import purge_expired as purge_expired_keys

log = logging.getLogger(__name__)

READING_SWEEP_SECONDS = 60
REMINDER_SECONDS = 30
PROACTIVE_SECONDS = 60
ARCHIVE_SECONDS = 6 * 3600
WEBHOOK_SECONDS = 5
ARRIVAL_SECONDS = 120


@dataclass
class Heartbeat:
    """What the status page knows about one background job (this process only)."""

    every_seconds: float
    runs: int = 0
    failures: int = 0
    last_run: float | None = None  # time.time() when the last run finished
    last_ok: float | None = None
    last_error: str | None = None
    last_message: str | None = None


HEARTBEATS: dict[str, Heartbeat] = {}


async def every(stop: asyncio.Event, seconds: float, name: str, job: Callable[[], str | None]) -> None:
    """Run ``job`` in a thread every ``seconds`` until ``stop`` is set. ``job`` returns a line to log, or None."""
    beat = HEARTBEATS.setdefault(name, Heartbeat(every_seconds=seconds))
    while not stop.is_set():
        try:
            message = await asyncio.to_thread(job)
            if message:
                log.info("%s: %s", name, message)
                beat.last_message = message[:200]
            beat.last_ok = time.time()
        except Exception as exc:  # keep the loop alive; the next tick retries
            log.exception("%s failed", name)
            beat.failures += 1
            beat.last_error = f"{type(exc).__name__}: {exc}"[:200]
        beat.runs += 1
        beat.last_run = time.time()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=seconds)


def sla_job() -> str | None:
    resumed = pipeline.watch_paused()
    n = sweep_breaches()
    risky = alerts.sweep_at_risk()
    purge_expired_keys()
    alerts.purge_old()
    done = [f"auto-escalated {n} ticket(s)"] if n else []
    done += [f"{resumed} paused ticket(s) now run on their travel anchor"] if resumed else []
    done += [f"alerted {risky} owner(s) of at-risk tickets"] if risky else []
    return "; ".join(done) or None


def translation_job() -> str | None:
    n = translate.sweep()
    return f"translated {n} ticket(s) or repl(ies)" if n else None


def webhook_job() -> str | None:
    n = webhooks.deliver_due()
    return f"delivered {n} webhook(s)" if n else None


def arrival_job() -> str | None:
    c = arrivals.sweep()
    c["holds released"] = planb.expire()
    done = [f"{v} {k}" for k, v in c.items() if v]
    return f"arrival radar: {', '.join(done)}" if done else None


def archive_job() -> str | None:
    n = archive.sweep()
    return f"archived {n} closed case(s)" if n else None


def ladder_job() -> str | None:
    done = supplier_ladder.sweep()
    return f"supplier ladder: {'; '.join(done)}" if done else None


def promise_job() -> str | None:
    c = promises.sweep()
    done = [f"{v} {k}" for k, v in c.items() if v]
    return f"promises: {', '.join(done)}" if done else None


def survey_job() -> str | None:
    n = surveys.sweep()
    return f"asked {n} agenc(ies) to rate a resolved ticket" if n else None


def proactive_job() -> str | None:
    opened = proactive.sweep()
    return f"opened {len(opened)} proactive case(s)" if opened else None


def email_reading_job() -> str | None:
    n = intake.recover_stale()
    return f"finished reading {n} email(s) left half-done" if n else None


def ticket_setup_job() -> str | None:
    done = pipeline.recover_unfinished()
    for ticket_id in done:
        ticket_reading.read_in_background(ticket_id)
    return f"finished setting up {len(done)} ticket(s) left half-done" if done else None


def ticket_reading_job() -> str | None:
    n = ticket_reading.recover_stale()
    return f"finished reading {n} ticket(s) left half-done" if n else None


def reminder_job() -> str | None:
    n = reminders.fire_due()
    return f"fired {n} reminder(s)" if n else None


def embedding_job() -> str | None:
    n = similar.embed_pending()
    return f"embedded {n} ticket(s)" if n else None


def outbox_job() -> str | None:
    n = outbox.send_due()
    return f"sent {n} email(s)" if n else None


def imap_job(poller: ImapPoller) -> Callable[[], str | None]:
    def job() -> str | None:
        res = poller.poll_once()
        return res.summary() if res.fetched else None

    return job


def start(stop: asyncio.Event, settings: Settings) -> list[asyncio.Task[None]]:
    tasks = [
        asyncio.create_task(every(stop, settings.sla_sweep_seconds, "SLA monitor", sla_job)),
        asyncio.create_task(every(stop, READING_SWEEP_SECONDS, "Email reading monitor", email_reading_job)),
        asyncio.create_task(every(stop, READING_SWEEP_SECONDS, "Ticket setup monitor", ticket_setup_job)),
        asyncio.create_task(every(stop, READING_SWEEP_SECONDS, "Ticket reading monitor", ticket_reading_job)),
        asyncio.create_task(every(stop, settings.outbox_poll_seconds, "Outbox", outbox_job)),
        asyncio.create_task(every(stop, REMINDER_SECONDS, "Reminders", reminder_job)),
        asyncio.create_task(every(stop, READING_SWEEP_SECONDS, "Embeddings", embedding_job)),
        asyncio.create_task(every(stop, PROACTIVE_SECONDS, "Proactive watch", proactive_job)),
        asyncio.create_task(every(stop, READING_SWEEP_SECONDS, "Translation", translation_job)),
        asyncio.create_task(every(stop, WEBHOOK_SECONDS, "Webhooks", webhook_job)),
        asyncio.create_task(every(stop, PROACTIVE_SECONDS, "Satisfaction surveys", survey_job)),
        asyncio.create_task(every(stop, PROACTIVE_SECONDS, "Promise ledger", promise_job)),
        asyncio.create_task(every(stop, ARRIVAL_SECONDS, "Arrival radar", arrival_job)),
        asyncio.create_task(every(stop, PROACTIVE_SECONDS, "Supplier ladder", ladder_job)),
        asyncio.create_task(every(stop, ARCHIVE_SECONDS, "Archive", archive_job)),
    ]
    if settings.mail_send_mode != "off":
        log.info("Outbox sending in %s mode%s", settings.mail_send_mode,
                 f" ({settings.mail_send_problem})" if settings.mail_send_problem else "")
    if settings.imap_enabled:
        log.info("IMAP poller watching %s@%s/%s every %ss", settings.imap_user, settings.imap_host,
                 settings.imap_folder, settings.imap_poll_seconds)
        tasks.append(asyncio.create_task(every(stop, settings.imap_poll_seconds, "IMAP poll", imap_job(ImapPoller(settings)))))
    elif settings.imap_host:
        log.warning("OPSDESK_IMAP_HOST is set but user or password is missing; IMAP poller is off")
    return tasks
