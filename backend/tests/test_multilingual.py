from datetime import UTC, datetime

import pytest

from app.ai import llm
from app.ai.language import detect
from app.ai.translate import TranslationOff, translate
from app.tickets.routing import AgentSnapshot, score_agents
from tests.fake_llm import FakeLLM

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Hotel cannot find our booking, guest arriving tonight. Please help.", "en"),
        ("Hola, el hotel nos cobra un suplemento que no estaba en la reserva. ¿Podéis confirmar con el proveedor?", "es"),
        ("Bonjour, la chambre n'est pas disponible pour nos clients, merci de confirmer la réservation.", "fr"),
        ("Guten Tag, das Hotel hat unsere Buchung nicht gefunden. Bitte bestätigen Sie das Zimmer.", "de"),
        ("الفندق يقول إنه لا يوجد حجز باسم الضيف، الرجاء المساعدة", "ar"),
        ("होटल ने हमारी बुकिंग रद्द कर दी, मेहमान कल पहुँच रहे हैं", "hi"),
        ("Bhai booking confirm nahi hui hai abhi tak, kripya jaldi check karo", "hi"),  # romanised Hindi
        ("酒店说没有我们的预订，请帮忙确认", "zh"),
        ("TBOH 4471882", "en"),  # too short to tell
        ("", "en"),
    ],
)
def test_detects_the_language(text, code):
    assert detect(text) == code


def agent(id, regions, langs, load=0, skills=("P1", "P2", "P3")):
    return AgentSnapshot(id, f"Agent {id}", tuple(regions), tuple(skills), 8, load, languages=tuple(langs))


def test_a_foreign_ticket_goes_to_a_speaker_even_when_another_agent_scores_higher():
    fresh, speaker = agent(1, ["IN"], ["en"], load=0), agent(2, ["IN"], ["en", "hi"], load=4)
    english = score_agents("IN", "P2", set(), {}, [fresh, speaker], NOW, language="en")
    assert english.agent_id == 1  # English: scores decide, as before
    hindi = score_agents("IN", "P2", set(), {}, [fresh, speaker], NOW, language="hi")
    assert hindi.agent_id == 2 and hindi.reason.startswith("Prefers a Hindi speaker · speaks Hindi")


def test_owner_of_the_case_still_comes_before_language():
    owner, speaker = agent(1, ["IN"], ["en"], load=3), agent(2, ["IN"], ["hi"])
    d = score_agents("IN", "P2", {1}, {1: 99}, [owner, speaker], NOW, active_owner_rank={1: 0}, language="hi")
    assert d.agent_id == 1


def test_no_speaker_on_shift_falls_back_and_says_so():
    d = score_agents("EU", "P2", set(), {}, [agent(1, ["EU"], ["en", "de"])], NOW, language="es")
    assert d.agent_id == 1 and d.reason.startswith("No Spanish speaker on shift")


def test_translation_masks_personal_details_and_keeps_order():
    fake = FakeLLM([{"translations": ["The hotel is charging a fee", "Write to me at [email]"]}])
    with llm.use_backend(fake):
        out = translate(["El hotel cobra una tasa", "Escríbeme a ana@example.com"], "en", "es", switch_on=True)
    assert out == ["The hotel is charging a fee", "Write to me at [email]"]
    sent = fake.calls[0]["messages"][1]["content"]
    assert "ana@example.com" not in sent and "from Spanish into English" in sent


def test_wrong_number_of_translations_is_rejected():
    with llm.use_backend(FakeLLM([{"translations": ["only one"]}])):
        assert translate(["a", "b"], "en", switch_on=True) is None


def test_translation_off_when_switched_off_or_no_provider():
    with llm.use_backend(FakeLLM()), pytest.raises(TranslationOff):
        translate(["hola"], "en", switch_on=False)
