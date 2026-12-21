"""Conservative phrase variants for otherwise empty searches."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_WORD = re.compile(r"[a-z]+|[а-яё]+")
_ENDINGS = (
    "ый ая ое ые ой ого ому ым ом ую ых ыми".split(),
    "ие ия ию ием ии ий иям иями иях".split(),
    "ий яя ее ие его ему им ем юю их ими".split(),
)
_NOUN_ENDINGS = ("", "а", "у", "ом", "е", "ы", "и", "ой", "ов", "ам", "ами", "ах")
_VOWELS = "аеёиоуыэюя"


def _plural(word: str) -> str:
    if word.endswith(("ch", "sh", "s", "x", "z")):
        return word + "es"
    if word.endswith("y") and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def _variants(word: str) -> set[str]:
    forms = {word}
    if len(word) < 4:
        return forms
    if word.isascii():
        if word.endswith(("ss", "us", "is")):
            if not word.endswith("is"):
                forms.add(_plural(word))
        elif word.endswith("ies") and word[-4] not in "aeiou":
            if len(word) >= 6:
                forms.add(word[:-3] + "y")
        elif word.endswith("s"):
            prefer_es = word.endswith(("sses", "uses", "xes"))
            candidates = (word[:-2], word[:-1]) if prefer_es else (word[:-1], word[:-2])
            for singular in candidates:
                if len(singular) >= 4 and _plural(singular) == word:
                    forms.add(singular)
                    break
        else:
            forms.add(_plural(word))
        return forms

    for group in _ENDINGS:
        ending = max((s for s in group if word.endswith(s)), key=len, default=None)
        if ending is None:
            continue
        base = word.removesuffix(ending)
        if len(base) < 4 or base[-1] in _VOWELS:
            continue
        if ending == "ой" and base.endswith("к"):
            continue
        forms.update(base + suffix for suffix in group)
        if ending != "ом":
            return forms

    ending = max((s for s in _NOUN_ENDINGS if word.endswith(s)), key=len)
    base = word.removesuffix(ending)
    if len(base) < 4 or base[-1] in _VOWELS:
        return forms
    plural = "и" if base[-1] in "гкхжчшщ" else "ы"
    if ending in ("ы", "и") and ending != plural:
        return forms
    endings = {"а", "у", "е", "ам", "ами", "ах", plural}
    if base.endswith("к") and base[-2] not in _VOWELS:
        endings.add("ой")
    else:
        endings.update(("", "ом", "ов", "ой"))
    forms.update(base + suffix for suffix in endings)
    return forms


@dataclass(frozen=True)
class WordForms:
    original: tuple[str, ...]
    alternatives: tuple[set[str], ...]
    pattern: re.Pattern[str]

    @classmethod
    def for_query(cls, query: str) -> WordForms | None:
        words = query.split()
        if not 1 <= len(words) <= 6:
            return None
        original = tuple(w.lower() for w in words)
        for word, lower in zip(words, original):
            if len(word) > 64 or not _WORD.fullmatch(lower) or word not in (lower, lower.capitalize()):
                return None
        alternatives = tuple(_variants(word) for word in original)
        if all(len(group) == 1 for group in alternatives):
            return None
        parts = []
        for group in alternatives:
            spellings = group | {word.capitalize() for word in group}
            parts.append("(?:" + "|".join(sorted(spellings)) + ")")
        expression = r"(?<![\w./-])" + r"\s+".join(parts) + r"(?![\w/-]|\.\w)"
        return cls(original, alternatives, re.compile(expression))

    def match(self, text: str) -> str | None:
        for match in self.pattern.finditer(text):
            start, end = match.span()
            if start and unicodedata.category(text[start - 1]).startswith("M"):
                continue
            if end < len(text) and unicodedata.category(text[end]).startswith("M"):
                continue
            words = match.group().split()
            if tuple(w.lower() for w in words) != self.original:
                return " ".join(words)
        return None
