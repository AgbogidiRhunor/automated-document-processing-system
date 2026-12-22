"""Document classification.

The default classifier is a *rule-based keyword scorer* — it is not an AI model.
To plug in an AI classifier later, subclass ``BaseClassifier`` and point the
``CLASSIFIER_BACKEND`` setting at it; the processing pipeline only depends on
the ``classify()`` interface and ``ClassificationResult``.
"""
import re
from dataclasses import dataclass, field
from functools import lru_cache

from django.conf import settings
from django.utils.module_loading import import_string

from classification.models import DocumentCategory

MAX_CLASSIFY_CHARS = 30_000


@dataclass
class ClassificationResult:
    category: DocumentCategory | None
    score: float
    method: str
    matches: dict = field(default_factory=dict)
    is_fallback: bool = False


class BaseClassifier:
    method = "base"

    def classify(self, text: str, filename: str = "") -> ClassificationResult:
        raise NotImplementedError


@lru_cache(maxsize=2048)
def _term_regex(term: str):
    return re.compile(r"(?<!\w)" + re.escape(term.lower()) + r"(?!\w)")


class RuleBasedClassifier(BaseClassifier):
    """Weighted keyword scoring using the keywords configured per category."""

    method = "rule"
    MAX_COUNT_PER_TERM = 5

    def classify(self, text, filename=""):
        categories = list(DocumentCategory.objects.filter(is_active=True))
        fallback = next((c for c in categories if c.is_fallback), None)
        name_words = re.sub(r"[_\-.]+", " ", filename or "")
        haystack = f"{(text or '')[:MAX_CLASSIFY_CHARS]}\n{name_words}".lower()

        best = None
        for category in categories:
            if category.is_fallback or not category.keywords:
                continue
            score, matches = self._score(category.keywords, haystack)
            if score < category.min_score:
                continue
            rank = (score, len(matches))
            if best is None or rank > best[0]:
                best = (rank, category, score, matches)
        if best:
            _, category, score, matches = best
            return ClassificationResult(category, round(score, 2), self.method, matches)
        return ClassificationResult(fallback, 0.0, self.method, {}, is_fallback=True)

    def _score(self, keywords, haystack):
        score, matches = 0.0, {}
        for term, weight in keywords.items():
            try:
                weight = float(weight)
            except (TypeError, ValueError):
                continue
            count = len(_term_regex(str(term)).findall(haystack))
            if count:
                matches[term] = count
                score += weight * min(count, self.MAX_COUNT_PER_TERM)
        return score, matches


def get_classifier() -> BaseClassifier:
    return import_string(settings.CLASSIFIER_BACKEND)()
