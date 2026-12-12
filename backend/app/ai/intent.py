"""Agency-intent auto-suggest (MVP-1).

Lightweight ML, not brittle keyword triggers: TF-IDF over word 1-2 grams plus
character 3-5 grams (robust to typos), into a multinomial logistic regression.
Trains in well under a second on startup. A suggestion is applied automatically
only at or above AUTO_APPLY_THRESHOLD; below it the ticket is flagged for review.
"""

from dataclasses import dataclass
from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

from app.ai.intent_data import INTENTS, TRAINING_EXAMPLES

AUTO_APPLY_THRESHOLD = 0.45
MODEL_VERSION = "tfidf-lr-v1"


@dataclass(frozen=True)
class IntentSuggestion:
    intent: str
    label: str
    confidence: float


@lru_cache(maxsize=1)
def _model() -> Pipeline:
    texts = [t for exs in TRAINING_EXAMPLES.values() for t in exs]
    labels = [k for k, exs in TRAINING_EXAMPLES.items() for _ in exs]
    pipe = Pipeline(
        [
            (
                "features",
                FeatureUnion(
                    [
                        ("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)),
                    ]
                ),
            ),
            ("clf", LogisticRegression(C=20, max_iter=3000)),
        ]
    )
    pipe.fit(texts, labels)
    return pipe


def warm_up() -> None:
    _model()


def suggest(text: str, k: int = 3) -> list[IntentSuggestion]:
    model = _model()
    probs = model.predict_proba([text])[0]
    order = probs.argsort()[::-1][:k]
    return [
        IntentSuggestion(str(model.classes_[i]), INTENTS[str(model.classes_[i])], round(float(probs[i]), 3))
        for i in order
    ]
