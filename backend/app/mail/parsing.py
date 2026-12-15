"""Turn a raw RFC 822 email (bytes from IMAP) into the intake's EmailIn.

Handles what real mail clients send: encoded headers (=?UTF-8?...?=), multipart
messages, HTML-only bodies, attachments and missing Message-IDs. Auto-replies,
bounces and bulk mail are skipped so an out-of-office never opens a ticket and
two auto-responders cannot loop through the support mailbox.
"""

import hashlib
import re
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.message import EmailMessage, MIMEPart
from email.utils import getaddresses
from html import unescape
from html.parser import HTMLParser
from typing import ClassVar

from app.mail.intake import EmailIn

MAX_BODY = 20000  # same cap as the webhook
_EMAIL = re.compile(r"^[^@\s<>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_BOUNCE_SENDERS = re.compile(r"^(mailer-daemon|postmaster|no-?reply|do-?not-?reply)@", re.IGNORECASE)
_AUTO_SUBJECT = re.compile(
    r"^\s*(auto(matic)?[\s-]*reply|out of (the )?office|undeliverable|delivery status notification|"
    r"mail delivery (failed|subsystem))\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Parsed:
    email: EmailIn | None
    skip_reason: str = ""


class _HtmlText(HTMLParser):
    """Minimal HTML → text: keeps line breaks at block tags, drops script/style."""

    _BLOCK: ClassVar[set[str]] = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "table"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self._quote = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("script", "style", "head"):
            self._skip += 1
        if tag == "blockquote":  # quoted history in HTML replies; clean_body drops ">" lines
            self._quote += 1
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head") and self._skip:
            self._skip -= 1
        if tag == "blockquote" and self._quote:
            self._quote -= 1
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._quote:
            data = "\n".join("> " + ln for ln in data.split("\n"))
        self.parts.append(data)

    def text(self) -> str:
        t = unescape("".join(self.parts)).replace("\xa0", " ")
        t = re.sub(r"[ \t]+", " ", t)
        return re.sub(r"\n\s*\n\s*\n+", "\n\n", t).strip()


def html_to_text(html: str) -> str:
    p = _HtmlText()
    p.feed(html)
    p.close()
    return p.text()


def _content(part: MIMEPart) -> str:
    try:
        return part.get_content()
    except (LookupError, UnicodeDecodeError):  # unknown or wrong charset: decode leniently
        raw = part.get_payload(decode=True)
        return raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else ""


def _body_and_attachments(msg: EmailMessage) -> tuple[str, list[str]]:
    attachments = [
        part.get_filename() or part.get_content_type()
        for part in msg.walk()
        if not part.is_multipart() and part.get_content_disposition() == "attachment"
    ]
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return "", attachments
    text = _content(part)
    if part.get_content_type() == "text/html":
        text = html_to_text(text)
    return text.replace("\r\n", "\n").strip(), attachments


def _is_automated(msg: EmailMessage, from_addr: str, subject: str) -> str:
    auto = (msg.get("Auto-Submitted") or "").strip().lower()
    if auto and auto != "no":
        return f"auto-submitted ({auto})"
    if (msg.get("Precedence") or "").strip().lower() in ("bulk", "junk", "list", "auto_reply"):
        return "bulk or list mail"
    if msg.get("X-Autoreply") or msg.get("X-Autorespond") or msg.get("List-Id"):
        return "auto-reply or mailing list"
    if msg.get_content_type() == "multipart/report":
        return "delivery report (bounce)"
    if _BOUNCE_SENDERS.match(from_addr):
        return "bounce or no-reply sender"
    if _AUTO_SUBJECT.match(subject):
        return "auto-reply subject"
    return ""


def parse_message(raw: bytes, own_addresses: frozenset[str] = frozenset()) -> Parsed:
    """Parse one raw email. Returns Parsed(email=None, skip_reason=...) for mail intake must ignore."""
    msg = message_from_bytes(raw, policy=policy.default)
    if not isinstance(msg, EmailMessage):  # policy.default always builds one
        raise TypeError("expected an EmailMessage")

    # The From address is who intake matches to an agency (Reply-To is not trusted for that).
    from_pairs = getaddresses([str(msg.get("From") or "")])
    from_name, from_addr = from_pairs[0] if from_pairs else ("", "")
    from_addr = from_addr.strip().lower()
    if not _EMAIL.match(from_addr):
        return Parsed(None, "no valid From address")
    if from_addr in own_addresses:
        return Parsed(None, "sent by the support mailbox itself")

    subject = re.sub(r"\s+", " ", str(msg.get("Subject") or "")).strip()
    reason = _is_automated(msg, from_addr, subject)
    if reason:
        return Parsed(None, reason)

    body, attachments = _body_and_attachments(msg)
    if attachments:
        body = (body + "\n\n" if body else "") + "[Attachments: " + ", ".join(attachments) + "]"
    if not body.strip():
        body = "(empty email)"

    message_id = str(msg.get("Message-ID") or "").strip()
    if not message_id:  # stable fallback so the same message fetched twice is still deduped
        message_id = f"<{hashlib.sha256(raw).hexdigest()[:32]}@no-message-id.opsdesk>"

    in_reply_to = str(msg.get("In-Reply-To") or "").strip()
    if not in_reply_to:  # some clients only send References; the last one is the direct parent
        refs = str(msg.get("References") or "").split()
        in_reply_to = refs[-1] if refs else ""

    return Parsed(
        EmailIn(
            message_id=message_id[:300],
            from_email=from_addr[:200],
            from_name=(from_name or "").strip()[:200],
            subject=subject[:300],
            body=body[:MAX_BODY],
            in_reply_to=in_reply_to[:300] or None,
        )
    )
