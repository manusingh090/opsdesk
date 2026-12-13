from datetime import UTC, datetime, timedelta

import pytest

from app.db.models import SideThreadParticipant
from app.tickets import supplier_portal as portal

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def _p(version: int = 0) -> SideThreadParticipant:
    return SideThreadParticipant(id=41, thread_id=7, kind="supplier", name="Desert Rose Reservations", email="res@desertrose.example", portal_version=version)


def test_links_are_signed_expire_and_carry_the_version():
    token, expires = portal.make_link(_p(2), NOW)
    claim = portal.read_link(token, NOW)
    assert claim == portal.LinkClaim(41, 2)
    assert portal.read_link(token, expires + timedelta(seconds=1)) is None
    pid, ver, exp, sig = token.split(".")
    assert portal.read_link(f"42.{ver}.{exp}.{sig}", NOW) is None  # someone else's recipient id
    assert portal.read_link(f"{pid}.3.{exp}.{sig}", NOW) is None  # forged version
    assert portal.read_link("nonsense", NOW) is None


def test_answers_need_what_they_promise():
    text, summary = portal.compose("confirmed", "", "HCN-88231", None)
    assert text.startswith("CONFIRMED. Confirmation number: HCN-88231") and "HCN-88231" in summary
    with pytest.raises(portal.PortalError):
        portal.compose("confirmed", "all good", "", None)  # no number, no confirmation
    with pytest.raises(portal.PortalError):
        portal.compose("cannot_honour", "", None, None)  # a reason is required
    assert "until 18:00" in portal.compose("more_time", "", None, "18:00")[1]
    with pytest.raises(portal.PortalError):
        portal.compose("reply", "   ", None, None)
