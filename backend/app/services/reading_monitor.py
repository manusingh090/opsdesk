"""Finishes reading that a crash or restart left half-done: emails still "reading"
(intake) and portal tickets still unread (ticket_reading). Safe to run on every API
instance: each item is decided under a row lock and checked again first."""

import asyncio
import logging

from . import intake, ticket_reading

log = logging.getLogger(__name__)


async def reading_monitor(stop: asyncio.Event, interval_seconds: int = 60) -> None:
    sweeps = (("email", intake.recover_stale), ("ticket", ticket_reading.recover_stale))
    while not stop.is_set():
        for what, sweep in sweeps:
            try:
                n = await asyncio.to_thread(sweep)
                if n:
                    log.info("finished reading %d %s(s) left half-done", n, what)
            except Exception:
                log.exception("reading monitor failed on %ss", what)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except TimeoutError:
            pass
