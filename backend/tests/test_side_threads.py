import pytest

from app.services.side_threads import Recipient, ThreadError, normalize_recipients, recipient_diff


def r(email, name="X", kind="supplier"):
    return Recipient(name, email, kind)


def test_normalize_trims_lowercases_and_dedupes():
    out = normalize_recipients([r(" Res@Hotel.example "), r("res@hotel.example", "Dup"), r("fo@hotel.example", "", "hotel")])
    assert [x.email for x in out] == ["res@hotel.example", "fo@hotel.example"]
    assert out[1].name == "fo@hotel.example"  # blank name falls back to the address


@pytest.mark.parametrize(
    "bad",
    [[], [r("not-an-email")], [r("a@b.example", kind="group")], [r(f"u{i}@x.example") for i in range(11)]],
)
def test_normalize_rejects(bad):
    with pytest.raises(ThreadError):
        normalize_recipients(bad)


def test_diff_by_email():
    before = [r("a@x.example"), r("b@x.example")]
    after = [r("b@x.example", "Renamed"), r("c@x.example")]
    added, removed = recipient_diff(before, after)
    assert [x.email for x in added] == ["c@x.example"]
    assert [x.email for x in removed] == ["a@x.example"]
