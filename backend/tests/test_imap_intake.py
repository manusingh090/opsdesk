from email.message import EmailMessage

from app.config import Settings
from app.services.imap_poller import MAX_ATTEMPTS, ImapPoller
from app.services.mail_parse import html_to_text, parse_message


def _msg(**headers: str) -> EmailMessage:
    m = EmailMessage()
    m["From"] = headers.pop("From", "Farah Ali <ops@skyline.demo>")
    m["To"] = "support@opsdesk.demo"
    m["Subject"] = headers.pop("Subject", "Refund for TBOH 4471882")
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    return m


def test_plain_email_maps_to_intake_fields():
    m = _msg(Message_ID="<abc@skyline.demo>", In_Reply_To="<prev@opsdesk.demo>")
    m.set_content("Guest still waiting for the refund.\n")
    p = parse_message(m.as_bytes())
    assert p.email is not None
    e = p.email
    assert (e.from_email, e.from_name, e.message_id, e.in_reply_to) == (
        "ops@skyline.demo", "Farah Ali", "<abc@skyline.demo>", "<prev@opsdesk.demo>"
    )
    assert e.subject == "Refund for TBOH 4471882"
    assert e.body == "Guest still waiting for the refund."


def test_encoded_subject_and_html_only_body():
    m = _msg(Subject="=?UTF-8?B?VXJnZW50OiBnw6RzdCBhdCByZWNlcHRpb24=?=")
    m.set_content("<html><head><style>p{}</style></head><body><p>Guest&nbsp;is at <b>reception</b></p>"
                  "<blockquote>old thread</blockquote></body></html>", subtype="html")
    e = parse_message(m.as_bytes()).email
    assert e is not None
    assert e.subject == "Urgent: gäst at reception"
    assert "Guest is at reception" in e.body
    assert "> old thread" in e.body  # quoted, so intake.clean_body drops it


def test_prefers_plain_part_and_lists_attachments():
    m = _msg()
    m.set_content("Plain text wins.")
    m.add_alternative("<p>HTML loses</p>", subtype="html")
    m.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="voucher.pdf")
    e = parse_message(m.as_bytes()).email
    assert e is not None
    assert e.body.startswith("Plain text wins.")
    assert e.body.endswith("[Attachments: voucher.pdf]")


def test_missing_message_id_gets_stable_fallback_and_references_thread():
    m = _msg(References="<a@x.demo> <b@x.demo>")
    m.set_content("hi")
    raw = m.as_bytes()
    a, b = parse_message(raw).email, parse_message(raw).email
    assert a is not None and b is not None
    assert a.message_id == b.message_id and a.message_id.endswith("@no-message-id.opsdesk>")
    assert a.in_reply_to == "<b@x.demo>"


def test_automated_and_own_mail_is_skipped():
    cases = [
        _msg(Auto_Submitted="auto-replied"),
        _msg(Precedence="bulk"),
        _msg(From="MAILER-DAEMON@mx.skyline.demo"),
        _msg(Subject="Out of Office: back Monday"),
        _msg(From="support@opsdesk.demo"),
        _msg(From="not an address"),
    ]
    for m in cases:
        m.set_content("x")
        p = parse_message(m.as_bytes(), frozenset({"support@opsdesk.demo"}))
        assert p.email is None and p.skip_reason, m["From"]
    ok = _msg(Auto_Submitted="no")
    ok.set_content("x")
    assert parse_message(ok.as_bytes()).email is not None


def test_html_to_text_drops_scripts():
    assert html_to_text("<script>alert(1)</script><div>a</div><div>b</div>") == "a\n\nb"


# --- poller --------------------------------------------------------------------------------


def _settings() -> Settings:
    return Settings(
        _env_file=None, db_admin_password="x", db_app_password="x", jwt_secret="x" * 32, demo_password="secret",
        imap_host="imap.test", imap_user="support@opsdesk.demo", imap_password="pw",
    )


class FakeImap:
    def __init__(self, messages: dict[bytes, bytes]) -> None:
        self.messages = messages
        self.flags: dict[bytes, set[str]] = {u: set() for u in messages}
        self.logged_out = False

    def select(self, folder):
        return "OK", [str(len(self.messages)).encode()]

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            return "OK", [b" ".join(u for u in self.messages if r"\Seen" not in self.flags[u])]
        if cmd == "FETCH":
            uid = args[0]
            return "OK", [(uid + b" (UID " + uid + b" BODY[] {n}", self.messages[uid]), b")"]
        if cmd == "STORE":
            uid, _, flags = args
            self.flags[uid] |= set(flags.strip("()").split())
            return "OK", []
        raise AssertionError(cmd)

    def logout(self):
        self.logged_out = True


def _raw(frm: str, mid: str, **h: str) -> bytes:
    m = _msg(From=frm, Message_ID=mid, **h)
    m.set_content("Refund please")
    return m.as_bytes()


def test_poller_feeds_intake_and_marks_seen_after_commit():
    imap = FakeImap({
        b"1": _raw("ops@skyline.demo", "<1@x>"),
        b"2": _raw("ops@skyline.demo", "<2@x>", Auto_Submitted="auto-replied"),
        b"3": _raw("stranger@gmail.com", "<3@x>"),
    })
    got = []

    def receive(e):
        got.append(e)
        return {"status": "unmatched" if "gmail" in e.from_email else "ticket_created"}

    res = ImapPoller(_settings(), connect=lambda: imap, receive=receive).poll_once()
    assert [e.message_id for e in got] == ["<1@x>", "<3@x>"]
    assert (res.fetched, res.created, res.unmatched, res.skipped, res.failed) == (3, 1, 1, 1, 0)
    assert all(r"\Seen" in f for f in imap.flags.values())
    assert imap.logged_out


def test_poller_retries_failures_then_flags_them():
    imap = FakeImap({b"7": _raw("ops@skyline.demo", "<7@x>")})

    def boom(e):
        raise RuntimeError("db down")

    poller = ImapPoller(_settings(), connect=lambda: imap, receive=boom)
    for _ in range(MAX_ATTEMPTS - 1):
        assert poller.poll_once().failed == 1
        assert imap.flags[b"7"] == set()  # left unread so the next tick retries
    poller.poll_once()
    assert imap.flags[b"7"] == {r"\Seen", r"\Flagged"}
    assert poller.poll_once().fetched == 0
