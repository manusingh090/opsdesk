"""Pull complaint emails from a real support mailbox over IMAP.

Every `imap_poll_seconds` the poller logs in, takes unread messages from the
folder, parses each (mail_parse) and hands it to the same intake the webhook
uses (intake.receive): Message-ID dedupe, sender → agency, threading, new
ticket, kill switch. A message is marked \\Seen only after intake has committed
it, so a crash between fetch and commit means it is fetched again next tick and
deduped by Message-ID. A message that keeps failing is marked \\Seen and
\\Flagged after MAX_ATTEMPTS so it cannot block the mailbox; it stays flagged in
the mail client for a person to look at.

Works with any IMAP mailbox (Gmail and Outlook need an app password).
"""

import asyncio
import imaplib
import logging
import ssl
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..config import Settings
from . import intake
from .mail_parse import parse_message

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BATCH = 50


@dataclass
class PollResult:
    fetched: int = 0
    created: int = 0
    appended: int = 0
    duplicate: int = 0
    unmatched: int = 0
    held: int = 0
    skipped: int = 0
    failed: int = 0

    def summary(self) -> str:
        return ", ".join(f"{k} {v}" for k, v in vars(self).items() if v)


@dataclass
class ImapPoller:
    settings: Settings
    connect: Callable[[], Any] | None = None  # tests inject a fake IMAP client
    receive: Callable[[intake.EmailIn], dict[str, Any]] = intake.receive
    attempts: dict[bytes, int] = field(default_factory=dict)

    def _connect(self) -> Any:
        if self.connect is not None:
            return self.connect()
        s = self.settings
        if s.imap_ssl:
            client = imaplib.IMAP4_SSL(s.imap_host, s.imap_port, ssl_context=ssl.create_default_context(), timeout=30)
        else:
            client = imaplib.IMAP4(s.imap_host, s.imap_port, timeout=30)
            client.starttls(ssl_context=ssl.create_default_context())
        client.login(s.imap_user, s.imap_password)
        return client

    def poll_once(self) -> PollResult:
        res = PollResult()
        own = frozenset(a.strip().lower() for a in [self.settings.imap_user, *self.settings.support_addresses] if a.strip())
        client = self._connect()
        try:
            typ, _ = client.select(self.settings.imap_folder)
            if typ != "OK":
                raise RuntimeError(f"Cannot open IMAP folder {self.settings.imap_folder!r}")
            typ, data = client.uid("SEARCH", None, "UNSEEN")
            if typ != "OK":
                raise RuntimeError("IMAP search failed")
            uids = (data[0] or b"").split()[:BATCH]
            for uid in uids:
                self._one(client, uid, own, res)
        finally:
            try:
                client.logout()
            except Exception:  # connection already gone; nothing to clean up
                pass
        return res

    def _one(self, client: Any, uid: bytes, own: frozenset[str], res: PollResult) -> None:
        try:
            typ, data = client.uid("FETCH", uid, "(BODY.PEEK[])")  # PEEK: stays unread until intake commits
            raw = next((part[1] for part in data or [] if isinstance(part, tuple)), None)
            if typ != "OK" or raw is None:
                raise RuntimeError(f"IMAP fetch of UID {uid.decode()} returned nothing")
            res.fetched += 1
            parsed = parse_message(raw, own)
            if parsed.email is None:
                log.info("IMAP UID %s skipped: %s", uid.decode(), parsed.skip_reason)
                res.skipped += 1
            else:
                out = self.receive(parsed.email)
                status = "duplicate" if out.get("duplicate") else out.get("status", "")
                key = {"ticket_created": "created", "appended": "appended", "duplicate": "duplicate",
                       "unmatched": "unmatched", "held": "held", "reading": "held"}.get(status)
                if key:
                    setattr(res, key, getattr(res, key) + 1)
            client.uid("STORE", uid, "+FLAGS", r"(\Seen)")
            self.attempts.pop(uid, None)
        except Exception:
            res.failed += 1
            n = self.attempts[uid] = self.attempts.get(uid, 0) + 1
            log.exception("IMAP UID %s failed (attempt %d of %d)", uid.decode(), n, MAX_ATTEMPTS)
            if n >= MAX_ATTEMPTS:
                try:
                    client.uid("STORE", uid, "+FLAGS", r"(\Seen \Flagged)")
                    self.attempts.pop(uid, None)
                    log.error("IMAP UID %s gave up after %d attempts; flagged in the mailbox", uid.decode(), n)
                except Exception:
                    log.exception("Could not flag IMAP UID %s", uid.decode())


async def imap_poller(stop: asyncio.Event, settings: Settings) -> None:
    poller = ImapPoller(settings)
    log.info("IMAP poller watching %s@%s/%s every %ss", settings.imap_user, settings.imap_host,
             settings.imap_folder, settings.imap_poll_seconds)
    while not stop.is_set():
        try:
            res = await asyncio.to_thread(poller.poll_once)
            if res.fetched:
                log.info("IMAP poll: %s", res.summary())
        except Exception:  # mailbox down or bad login: keep the loop alive; next tick retries
            log.exception("IMAP poll failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.imap_poll_seconds)
        except TimeoutError:
            pass
