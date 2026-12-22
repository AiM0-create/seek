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
