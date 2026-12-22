"""Finding a setting by a word: its text and synonyms, no GTK.

Every word typed must match. A lone letter matches only the first letter of
a word (or it would be in every row); longer words match anywhere."""

import re


def text_of(*parts):
    return " ".join(p for p in parts if p).lower()


def matches(text, query):
    """Whether a row's text (from text_of) has every word of the query."""
    words = query.lower().split()
    firsts = None
    for w in words:
        if len(w) == 1:
            if firsts is None:
                firsts = {s[0] for s in re.findall(r"\w+", text)}
            if w not in firsts:
                return False
        elif w not in text:
            return False
    return bool(words)
