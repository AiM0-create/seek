"""Finding a setting by a word: its text and synonyms, no GTK.

Every word typed must match. A lone letter matches only the first letter of
a word (or it would be in every row); longer words match anywhere. When that
finds nothing, the words of a wish are let go: "how do I move the tabs to the
bottom" is "tabs bottom"."""

import re

WISH = frozenset("a an and are as at be by can change disable do does enable find for from get give go hide how i in is it its keep "
                 "make me move my of off on or put remove see seek set setting settings show stop switch that the this to turn "
                 "use want what where which with you your".split())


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


def core(query):
    """The words that say which setting it is about."""
    return [w for w in re.findall(r"\w+", query.lower()) if w not in WISH]


def find(texts, query):
    """Which of `texts` the query means, by their places."""
    found = [i for i, text in enumerate(texts) if matches(text, query)]
    words = " ".join(core(query))
    return found or [i for i, text in enumerate(texts) if matches(text, words)]


def named(names, query, most=2):
    """For the address field, where most of what is typed is for the web:
    every word that counts must begin one of the setting's own."""
    words = core(query)
    if not words or max(map(len, words)) < 3:
        return []
    out = []
    for i, (title, name) in enumerate(names):
        own = re.findall(r"\w+", name)
        if all(any(o.startswith(w) for o in own) for w in words):
            first = title.lower().split()
            out.append((-sum(any(o.startswith(w) for o in first) for w in words), i))
    return [i for _n, i in sorted(out)[:most]]
