"""Name, street and care-type normalization for matching.

Matching is deliberately conservative: two records are only treated as the
same facility when their normalized street, city and state agree exactly.
"""

import re
from difflib import SequenceMatcher

_PUNCT = re.compile(r"[^\w\s]")

# Word-level expansions applied to facility names.
_NAME_ABBREV = {
    "rehab": "rehabilitation",
    "centre": "center",
}

# Word-level expansions applied to street addresses.
_STREET_ABBREV = {
    "st": "street",
    "ave": "avenue",
    "dr": "drive",
    "rd": "road",
    "ln": "lane",
    "w": "west",
    "nw": "northwest",
    "pk": "pike",
}

# Website care vocabulary -> CRM care vocabulary.
_CARE_MAP = {
    "short-term rehabilitation & nursing": "Skilled Nursing",
    "memory support": "Memory Care",
}


def _words(text):
    """Lowercase, strip punctuation, and split into words."""
    return _PUNCT.sub("", (text or "").lower()).split()


def normalize_name(name):
    """Lowercase, strip punctuation, rehab -> rehabilitation, centre -> center."""
    return " ".join(_NAME_ABBREV.get(word, word) for word in _words(name))


def normalize_street(street):
    """Lowercase, strip punctuation and expand street suffixes/directionals."""
    return " ".join(_STREET_ABBREV.get(word, word) for word in _words(street))


def normalize_care(care):
    """Map website care labels onto the CRM vocabulary; otherwise title-case."""
    key = (care or "").strip().lower()
    if key in _CARE_MAP:
        return _CARE_MAP[key]
    return (care or "").strip().title()


def name_similarity(a, b):
    """0..1 similarity between two facility names (normalized first)."""
    return SequenceMatcher(None, normalize_name(a), normalize_name(b)).ratio()
