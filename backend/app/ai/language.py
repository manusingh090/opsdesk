"""Which language a message is in, offline and instant (no LLM).

Used at intake, before routing, so a ticket can go to an agent who speaks the agency's
language. Scripts decide non-Latin languages; for Latin script, the most frequent
function words decide. Short or unclear text counts as English (no change in routing).
Romanised Hindi ("Hinglish"), common in Indian agency mail, is recognised too.
"""

import re

LANGUAGES: dict[str, str] = {
    "en": "English", "ar": "Arabic", "hi": "Hindi", "es": "Spanish", "fr": "French", "de": "German",
    "pt": "Portuguese", "it": "Italian", "ru": "Russian", "zh": "Chinese", "ja": "Japanese", "th": "Thai",
    # Spoken by staff (for profiles); not detected in messages.
    "ml": "Malayalam", "ta": "Tamil", "mr": "Marathi", "ur": "Urdu",
}

_SCRIPTS = (
    ("ar", re.compile(r"[\u0600-\u06FF\u0750-\u077F]")),
    ("hi", re.compile(r"[\u0900-\u097F]")),
    ("ru", re.compile(r"[\u0400-\u04FF]")),
    ("th", re.compile(r"[\u0E00-\u0E7F]")),
    ("ja", re.compile(r"[\u3040-\u30FF]")),  # kana: Japanese even when kanji are present
    ("zh", re.compile(r"[\u4E00-\u9FFF]")),
)

_WORDS: dict[str, set[str]] = {
    "en": {"the", "and", "is", "are", "was", "were", "please", "our", "we", "you", "your", "for", "with", "this", "that", "have", "has", "not", "booking", "hotel", "guest", "refund", "room"},
    "es": {"el", "la", "los", "las", "es", "está", "están", "por", "para", "con", "una", "nuestro", "nuestra", "nuestros", "hola", "gracias", "reserva", "habitación", "usted", "podéis", "pueden", "que", "del", "muy", "pero", "también"},
    "fr": {"le", "la", "les", "est", "sont", "pour", "avec", "une", "nous", "vous", "notre", "nos", "bonjour", "merci", "réservation", "chambre", "pas", "mais", "aussi", "très", "des", "du", "au"},
    "de": {"der", "die", "das", "ist", "sind", "für", "mit", "eine", "wir", "sie", "unser", "unsere", "bitte", "danke", "buchung", "zimmer", "nicht", "aber", "auch", "sehr", "und", "den", "dem"},
    "pt": {"o", "os", "as", "é", "são", "para", "com", "uma", "nós", "você", "nosso", "nossa", "obrigado", "reserva", "quarto", "não", "mas", "também", "muito", "do", "da"},
    "it": {"il", "gli", "le", "è", "sono", "per", "con", "una", "noi", "voi", "nostro", "nostra", "grazie", "prenotazione", "camera", "non", "ma", "anche", "molto", "della"},
    "hi": {"hai", "hain", "nahi", "nahin", "kya", "kripya", "jaldi", "abhi", "hum", "aap", "hamara", "hamare", "kab", "kyun", "karo", "kijiye", "raha", "rahe", "gaya", "mila", "kuch", "bhi"},
}
_TOKEN = re.compile(r"[a-zà-öø-ÿ]+")


def detect(text: str | None) -> str:
    """ISO 639-1 code of ``text``; "en" when unsure."""
    if not text:
        return "en"
    letters = sum(1 for ch in text if ch.isalpha())
    if letters == 0:
        return "en"
    for code, pattern in _SCRIPTS:
        if len(pattern.findall(text)) >= max(3, 0.2 * letters):
            return code
    tokens = _TOKEN.findall(text.lower())
    if len(tokens) < 4:
        return "en"
    counts = {code: sum(1 for t in tokens if t in words) for code, words in _WORDS.items()}
    best = max(counts, key=lambda c: counts[c])
    if best == "en" or counts[best] < 2 or counts[best] <= counts["en"]:
        return "en"
    return best


def name(code: str | None) -> str:
    return LANGUAGES.get(code or "en", code or "English")
