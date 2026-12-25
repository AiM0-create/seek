"""What two computers agree on: bookmarks, passwords and settings as a flat
map of items, history beside it. Plain values in and out, nothing read or
written here, no GTK (the rules are Search's SyncMerge.swift, MIT).

An item is key -> [value, when, who]; a value of None marks one deleted. Each
computer keeps the map it last agreed on. What differs from it was changed
here since; the latest change wins everywhere, whatever order files are read."""

import math

KINDS = {"bookmarks": ("bm:", "order:"), "passwords": ("pw:",), "settings": ("set:",)}
FORGET_S = 365 * 86400  # a deletion is remembered this long
FLOOR = 5  # this many of a kind gone at once is a file that didn't read, not a choice
ROOT = "root"
VISITS = 2000  # as many as a history keeps (history.py)
CLEARED = 200


def beats(a, b):
    """Whether item a wins over b: the same answer on every computer."""
    def rank(i):
        return i[1], i[2], i[0] is None, "" if i[0] is None else repr(i[0])

    return rank(a) > rank(b)


def valid(items):
    """Another computer's items without those that make no sense."""
    out = {}
    for key, i in items.items() if isinstance(items, dict) else ():
        if (isinstance(key, str) and isinstance(i, list) and len(i) == 3 and type(i[1]) in (int, float)
                and math.isfinite(i[1]) and i[1] >= 0 and isinstance(i[2], str) and i[2]):
            out[key] = i
    return out


def merge(*maps):
    out = {}
    for m in maps:
        for key, i in m.items():
            if key not in out or beats(i, out[key]):
                out[key] = i
    return out


def stamp(current, base, me, now, prefixes, joining):
    """The items of one kind as they are here (`current`, key -> value) over
    what was last agreed. Joining, they are stamped 0: what is already in the
    folder wins, and nothing only this computer has is lost."""
    mine = {k: i for k, i in base.items() if k.startswith(prefixes)}
    # Later than anything seen: a clock that runs behind still wins over a value it saw.
    when = 0 if joining else max([now, *(i[1] + 0.001 for i in mine.values())])
    out = dict(mine)
    for key, value in current.items():
        if key not in mine or mine[key][0] != value:
            out[key] = [value, when, me]
    there = [k for k, i in mine.items() if i[0] is not None and k not in current]
    lost = [p for p in prefixes if sum(k.startswith(p) for k in there) >= FLOOR and not any(k.startswith(p) for k in current)]
    if not joining and not lost and prefixes != KINDS["settings"]:  # one not known here is a newer Seek's
        for key in there:
            out[key] = [None, when, me]
    return out


def agree(current, base, joined, theirs, me, now):
    """One pass. `current`: {kind: {key: value}} of the kinds switched on here,
    `joined`: those that were at the last pass. -> the map all agree on."""
    out = {}
    for kind, now_here in current.items():
        prefixes = KINDS[kind]
        others = [{k: i for k, i in m.items() if k.startswith(prefixes)} for m in theirs]
        mine = stamp(now_here, base if kind in joined else {}, me, now, prefixes,
                     kind not in joined and any(others))
        out.update(merge(mine, *others))
    return {k: i for k, i in out.items() if i[0] is not None or i[1] >= now - FORGET_S}


def live(items, kind):
    return {k: i[0] for k, i in items.items() if i[0] is not None and k.startswith(KINDS[kind])}


# -- bookmarks ---------------------------------------------------------------------

def flat(tree):
    """A bookmark tree as items. Each says which folder it is in: one added
    here while its folder was put in another order there is still in it."""
    out = {}

    def walk(nodes, parent):
        out[f"order:{parent}"] = [n["id"] for n in nodes]
        for n in nodes:
            value = {"title": n["title"], "in": parent}
            if "url" in n:
                value["url"] = n["url"]
            if "from" in n:
                value["from"] = n["from"]
            out[f"bm:{n['id']}"] = value
            if "children" in n:
                walk(n["children"], n["id"])

    walk(tree, ROOT)
    return out


def grown(items):
    """The tree of flat()'s items. What has lost its folder, or is in a circle
    of folders moved into each other, is at the top."""
    nodes, where, orders = {}, {}, {}
    for key, v in items.items():
        if key.startswith("order:") and isinstance(v, list):
            orders[key[6:]] = {k: i for i, k in reversed(list(enumerate(v))) if isinstance(k, str)}
        elif key.startswith("bm:") and isinstance(v, dict):
            title = v["title"] if isinstance(v.get("title"), str) else ""
            n = {"id": key[3:], "title": title}
            if "url" not in v:
                n["children"] = []
            elif isinstance(v["url"], str) and v["url"].startswith(("http://", "https://", "file://")):
                n["url"] = v["url"]
            else:
                continue
            if isinstance(v.get("from"), str):
                n["from"] = v["from"]
            nodes[n["id"]], where[n["id"]] = n, v.get("in")
    kids = {}
    for id in nodes:
        up, seen = where[id], {id}
        while up in nodes and "children" in nodes[up] and up not in seen:
            seen.add(up)
            up = where[up]
        parent = where[id]
        if up in seen and min(seen) == id or parent not in nodes or "children" not in nodes[parent]:
            parent = ROOT
        kids.setdefault(parent, []).append(id)
    tree = []
    for parent, ids in kids.items():
        order = orders.get(parent, {})
        ids.sort(key=lambda i: (order.get(i, len(order)), i))
        (tree if parent == ROOT else nodes[parent]["children"]).extend(nodes[i] for i in ids)
    return tree


def adopt(tree, theirs):
    """Joining: a bookmark both have, in the same folder, is one. The tree
    here takes the ids of theirs."""
    def walk(mine, others):
        free = {}
        for n in others:
            free.setdefault((n["title"] if "children" in n else None, n.get("url")), []).append(n)
        for n in mine:
            same = free.get((n["title"] if "children" in n else None, n.get("url")))
            if same:
                other = same.pop(0)
                n["id"] = other["id"]
                if "children" in n:
                    walk(n["children"], other["children"])

    walk(tree, theirs)


# -- history -------------------------------------------------------------------------

def dropped(visits, history):
    """Those of `visits` that were deleted or cleared somewhere."""
    return [u for u, v in visits.items()
            if v[2] <= history["gone"].get(u, -1) or any(a <= v[2] <= b for a, b in history["cleared"])]


def visits(maps):
    """Every computer's history as one: {"visits": {url: [title, count, last]},
    "gone": {url: when it was deleted}, "cleared": [[from, to]]}."""
    out, gone, cleared = {}, {}, set()

    def number(n):
        return type(n) in (int, float) and math.isfinite(n)

    for m in maps:
        m = m if isinstance(m, dict) else {}
        for url, when in m["gone"].items() if isinstance(m.get("gone"), dict) else ():
            if number(when):
                gone[url] = max(when, gone.get(url, 0))
        for c in m["cleared"] if isinstance(m.get("cleared"), list) else ():
            if isinstance(c, list) and len(c) == 2 and all(map(number, c)):
                cleared.add(tuple(c))
        for url, v in m["visits"].items() if isinstance(m.get("visits"), dict) else ():
            if not (isinstance(v, list) and len(v) == 3 and isinstance(v[0], str) and number(v[1]) and number(v[2])):
                continue
            old = out.get(url)
            late = v if old is None or (v[2], v[0]) > (old[2], old[0]) else old
            out[url] = [late[0] or v[0] or (old[0] if old else ""), max(1, int(max(v[1], old[1] if old else 0))), late[2]]
    for u in dropped(out, {"gone": gone, "cleared": cleared}):
        del out[u]
    latest = sorted(out, key=lambda u: (-out[u][2], u))[:VISITS]
    return {"visits": {u: out[u] for u in latest}, "gone": gone,
            "cleared": [list(c) for c in sorted(cleared, key=lambda c: c[1])[-CLEARED:]]}
