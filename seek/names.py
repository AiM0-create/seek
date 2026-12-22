"""Host names as they're safe to show (pure Python).

A name in another alphabet is shown in its own letters only when none of its
labels can pass for a Latin one, by Search's rules; otherwise as the punycode
it really is: xn--80ak6aa92e.com, not "apple.com" in Cyrillic letters."""

import re
import unicodedata

# Passes for a plain letter: ı ĸ (k) þ (p) ð (d) ŀ ŉ ſ.
_CONFUSED = {0xF0, 0xFE, 0x131, 0x138, 0x13F, 0x140, 0x149, 0x17F}
# A stroke, a slash or a ring, which beside Latin read as - / l or o.
_STROKES = {0x30FC, 0x30CE, 0x4E00, 0x4E28, 0x4E36, 0x30FD, 0x30FE}
_SCRIPTS = {
    "latin": ((0x61, 0x7A), (0xDF, 0xF6), (0xF8, 0x17F)),
    "cjk": ((0x3041, 0x3096), (0x309D, 0x309F), (0x30A1, 0x30FF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF)),
    "hangul": ((0xAC00, 0xD7A3),),
    "arabic": ((0x620, 0x64A), (0x660, 0x669), (0x671, 0x6D3), (0x6F0, 0x6FF)),
    "hebrew": ((0x5D0, 0x5EA),),
    "thai": ((0xE01, 0xE3A), (0xE40, 0xE4E), (0xE50, 0xE59)),
    "devanagari": ((0x901, 0x939), (0x93C, 0x94D), (0x950, 0x950), (0x966, 0x96F)),
}


def safe(label):
    scripts, strokes = set(), False
    for c in label:
        v = ord(c)
        if c in "0123456789-":
            continue
        if v in _CONFUSED:
            return False
        script = next((s for s, spans in _SCRIPTS.items() if any(a <= v <= b for a, b in spans)), None)
        if script is None:
            return False
        scripts.add(script)
        strokes = strokes or v in _STROKES
    others = scripts - {"latin"}
    if len(others) > 1:
        return False
    if "latin" not in scripts or not others:
        return True
    return not strokes and others <= {"cjk", "hangul"}


def ascii_of(host):
    """The host as it's looked up: other alphabets as punycode."""
    if host.isascii():
        return host.lower()
    labels = unicodedata.normalize("NFKC", host.lower()).split(".")
    return ".".join(x if x.isascii() else "xn--" + x.encode("punycode").decode() for x in labels)


def display(host):
    """The host as it's shown. One unsafe label, and it's all punycode."""
    host = ascii_of(host)
    if "xn--" not in host:
        return host
    shown = []
    for label in host.split("."):
        if label.startswith("xn--"):
            try:
                text = label[4:].encode().decode("punycode")
            except (UnicodeError, ValueError):
                return host
            if not text or text.isascii() or not safe(text):
                return host
            label = text
        shown.append(label)
    return ".".join(shown)


_HOST = re.compile(r"^([a-z][a-z0-9+.-]*://(?:[^/?#@]*@)?)([^/?#:@\[\]]+)", re.I)


def address(url):
    """The whole address with its host as it's safe to show."""
    m = _HOST.match(url or "")
    return m[1] + display(m[2]) + url[m.end():] if m else url or ""
