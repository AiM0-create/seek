"""What was typed: an address, words for a site, or a search. No GTK.

The rules are Search's (Address.swift, SiteSearch.swift, Fuzzy.swift)."""

import re
from urllib.parse import parse_qsl, quote, urlsplit

SCHEMES = ("http", "https", "file", "about", "data", "seek", "view-source")
LOCAL_ENDS = (".localhost", ".local", ".lan", ".home", ".home.arpa", ".localdomain", ".internal")
_LABEL = re.compile(r"^[^\W_]([\w-]*[^\W_])?$")


def _ipv4(host):
    parts = host.split(".")
    return len(parts) == 4 and all(p.isascii() and p.isdigit() and int(p) <= 255 for p in parts)


def is_local(host):
    """This computer or its own network, where https is rarely to be had."""
    host = (host or "").lower().strip("[]")
    if not host or "." not in host or host.endswith(LOCAL_ENDS) or ":" in host:
        return True
    if _ipv4(host):
        a, b, *_ = (int(p) for p in host.split("."))
        return a in (0, 10, 127) or (a, b) == (192, 168) or a == 172 and 16 <= b <= 31
    return False


def is_host(host):
    if host.lower() == "localhost" or _ipv4(host):
        return True
    labels = host.split(".")
    return (len(labels) >= 2 and all(_LABEL.match(p) for p in labels)
            and len(labels[-1]) >= 2 and not any(c.isdigit() for c in labels[-1].removeprefix("xn--")[:1]))


def parse(text):
    """The address `text` is, or None when it's words to search for."""
    text = text.strip()
    if not text or re.search(r"\s", text) and not text.lower().startswith("data:"):
        return None
    if text.lower().startswith(("about:", "data:", "view-source:")):
        return text
    if "://" in text:
        scheme, rest = text.split("://", 1)
        if scheme.lower() not in SCHEMES or not rest:
            return None
        return re.sub(r"^(https?://)0\.0\.0\.0(?=[:/?#]|$)", r"\1localhost", text, flags=re.I)
    head = re.split(r"[/?#]", text, maxsplit=1)[0]
    rest = text[len(head):]
    if "@" in head:
        return None  # an email address
    v6 = re.match(r"^\[[0-9a-f:.]+\](:\d{1,5})?$", head, re.I)
    if v6:
        return "http://" + text
    host, colon, port = head.partition(":")
    if colon and not (port.isascii() and port.isdigit() and int(port) <= 65535):
        return None
    if not is_host(host) and not (colon and _LABEL.match(host)):
        return None
    if host == "0.0.0.0":
        host = "localhost"
    return ("http://" if is_local(host) else "https://") + host + colon + port + rest


# -- sites that can be searched ------------------------------------------------------

class Site:
    def __init__(self, name, host, template, *aliases):
        self.name, self.host, self.template, self.aliases = name, host, template, aliases

    def url(self, words):
        return self.template.replace("%s", quote(words, safe="-._~"))

    def query_of(self, url):
        """The words searched for, if `url` is one of this site's results."""
        want, got = urlsplit(self.template), urlsplit(url)
        if (got.hostname or "").removeprefix("www.") != want.hostname.removeprefix("www."):
            return None
        if "%s" in want.path:
            before, after = want.path.split("%s")
            path = got.path
            if path.startswith(before) and path.endswith(after) and len(path) > len(before) + len(after):
                from urllib.parse import unquote
                return unquote(path[len(before):len(path) - len(after)]).split("/", 1)[0]
            return None
        key = next(k for k, v in parse_qsl(want.query) if "%s" in v)
        if got.path.rstrip("/") != want.path.rstrip("/"):
            return None
        return next((v.strip() for k, v in parse_qsl(got.query) if k == key and v.strip()), None)


SITES = [
    Site("Google", "google.com", "https://www.google.com/search?q=%s", "g"),
    Site("YouTube", "youtube.com", "https://www.youtube.com/results?search_query=%s", "yt"),
    Site("Reddit", "reddit.com", "https://www.reddit.com/search/?q=%s"),
    Site("Wikipedia", "wikipedia.org", "https://en.wikipedia.org/w/index.php?search=%s", "wiki"),
    Site("GitHub", "github.com", "https://github.com/search?q=%s", "gh"),
    Site("Stack Overflow", "stackoverflow.com", "https://stackoverflow.com/search?q=%s", "so"),
    Site("MDN", "developer.mozilla.org", "https://developer.mozilla.org/en-US/search?q=%s"),
    Site("Amazon", "amazon.com", "https://www.amazon.com/s?k=%s"),
    Site("Maps", "maps.google.com", "https://www.google.com/maps/search/%s"),
    Site("X", "x.com", "https://x.com/search?q=%s", "twitter"),
    Site("ChatGPT", "chatgpt.com", "https://chatgpt.com/?q=%s", "gpt"),
    Site("Claude", "claude.ai", "https://claude.ai/new?q=%s"),
    Site("Perplexity", "perplexity.ai", "https://www.perplexity.ai/search?q=%s"),
    Site("IMDb", "imdb.com", "https://www.imdb.com/find/?q=%s"),
    Site("Spotify", "open.spotify.com", "https://open.spotify.com/search/%s"),
    Site("Figma Community", "figma.com", "https://www.figma.com/community/search?query=%s", "figma"),
]


def site_for(text, visits=lambda host: 0):
    """The site Tab would search, for the start of its name, host or alias."""
    typed = text.strip().lower()
    if len(typed) < 2 or "/" in typed:
        return None
    found = [s for s in SITES if any(n.startswith(typed) for n in (s.name.lower(), s.host, *s.aliases))]
    if not found:
        return None
    for s in found:
        if typed in (s.name.lower(), s.host, *s.aliases):
            return s
    found.sort(key=lambda s: (len(s.name), -visits(s.host)))
    most = max(found, key=lambda s: visits(s.host))
    if visits(most.host) >= max(10, 3 * visits(found[0].host)):
        return most
    return found[0]


def keyword(text):
    """(site, words) for "yt cats": an alias or a one-word name, then words."""
    first, _space, words = text.strip().partition(" ")
    first, words = first.lower(), words.strip()
    if not words:
        return None
    for s in SITES:
        if first in s.aliases or len(s.aliases) == 0 and first == s.name.lower() and len(first) > 3 and first != "claude":
            return s, words
    return None


# -- typing mistakes -----------------------------------------------------------------

def slips(word):
    """How many mistakes a word this long may have."""
    return 0 if len(word) < 4 else 1 if len(word) < 8 else 2


def nearly(typed, word):
    """Whether `typed` is the start of `word` but for a slip or two. The
    first letter must be right, or the first two swapped."""
    allowed = slips(typed)
    if word.startswith(typed):
        return True
    if not allowed or len(word) < 2:
        return False
    if typed[0] != word[0] and typed[:2] != word[1] + word[0]:
        return False
    # Damerau distance to every start of the word; only the best counts.
    word = word[:len(typed) + allowed]
    before, row = None, list(range(len(word) + 1))
    for i, a in enumerate(typed, 1):
        new = [i]
        for j, b in enumerate(word, 1):
            cost = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (a != b))
            if before and i > 1 and j > 1 and a == word[j - 2] and typed[i - 2] == b:
                cost = min(cost, before[j - 2] + 1)
            new.append(cost)
        if min(new) > allowed:
            return False
        before, row = row, new
    return min(row) <= allowed


# -- an address without its trackers ---------------------------------------------------

_TRACKERS = {"fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid", "yclid", "twclid", "ttclid", "mc_eid", "igshid",
             "igsh", "_hsenc", "_hsmi", "mkt_tok"}
_SIGNED = {"x-amz-signature", "x-goog-signature", "signature", "sig"}


def clean(url):
    """The address without what only tells the site who shared it. The rest
    keeps its order and spelling; a signed address is left alone."""
    head, hash_, fragment = url.partition("#")
    base, mark, query = head.partition("?")
    if not mark:
        return url
    parts = query.split("&")
    names = [p.split("=", 1)[0].lower() for p in parts]
    if _SIGNED & set(names):
        return url
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    drop = _TRACKERS | ({"si"} if host.endswith(("youtube.com", "youtu.be", "spotify.com")) else set())
    kept = [p for p, n in zip(parts, names) if n not in drop and not n.startswith("utm_")]
    return base + (mark + "&".join(kept) if kept else "") + hash_ + fragment
