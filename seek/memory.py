"""Giving memory back: glibc keeps what a big job freed until it's asked."""

import ctypes
import os

GREW_MB = 64  # worth asking for, since the last time

_libc = None
_last = None


def pss_mb(pid="self"):
    """What a process really costs, its share of shared pages included."""
    try:
        with open(f"/proc/{pid}/smaps_rollup") as f:
            for line in f:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) / 1024
    except (OSError, ValueError):
        pass
    return 0.0


def _started(wanted):
    """The processes Seek started, near or far, whose name is `wanted`(name)."""
    parent, some = {}, []
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{p}/stat") as f:
                name, rest = f.read().split("(", 1)[1].rsplit(")", 1)
            parent[p] = rest.split()[1]
            if wanted(name):
                some.append(p)
        except (OSError, IndexError):
            pass
    me = str(os.getpid())
    for p in some:
        up = parent[p]
        while up in parent and up != me:  # the sandbox's processes stand between
            up = parent[up]
        if up == me:
            yield p


def _is_page(name):
    return name.startswith("WebKitWebProc")


def pages_mb():
    """What the pages' processes hold between them. Only what is theirs alone,
    a little under what they cost: it is read once a minute while somebody
    browses, and the exact figure takes the kernel far longer."""
    total = 0
    for p in _started(_is_page):
        try:
            with open(f"/proc/{p}/status") as f:
                total += next(int(line.split()[1]) for line in f if line.startswith("RssAnon:")) / 1024
        except (OSError, StopIteration):
            pass
    return total


def own_mb():
    """What Seek costs without its pages: the window, and what fetches for them all."""
    return pss_mb() + sum(pss_mb(p) for p in _started(lambda name: not _is_page(name)))


def allowed_mb(percent):
    """How much `percent` of this computer's memory is."""
    return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024 / 1024 * percent / 100


def trim():
    """Hand freed memory back to the system now."""
    global _libc, _last
    try:
        _libc = _libc or ctypes.CDLL("libc.so.6")
        _libc.malloc_trim(ctypes.c_size_t(0))
    except (OSError, AttributeError):
        pass  # not glibc: nothing to ask
    _last = pss_mb()


def trim_if_grown():
    """trim(), when this process has grown by GREW_MB since it last looked."""
    global _last
    now = pss_mb()
    if _last is None or now < _last:
        _last = now
    elif now - _last > GREW_MB:
        trim()
