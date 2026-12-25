"""Groups: named runs of tabs in the column, under a heading that folds.

A group of pinned tabs is called a folder; its tabs are rows under its
heading, where a loose pin is a square. A group is kept by its tabs (each
has `group`): their order is its place, and with the last of them it's gone.

No GTK here, so it can be tested anywhere."""

import uuid

MOST = 40  # letters in a name
COLOURS = 6  # as spaces.COLOURS


class Group:
    def __init__(self, name="", colour=0, pinned=False, collapsed=False, id=None):
        self.id = id or uuid.uuid4().hex
        self.name = name
        self.colour = colour
        self.pinned = pinned  # a folder
        self.collapsed = collapsed

    @property
    def word(self):
        return "Folder" if self.pinned else "Group"

    def record(self):
        return {"id": self.id, "name": self.name, "colour": self.colour, "pinned": self.pinned, "collapsed": self.collapsed}


def parse(value):
    """The groups of a stored row, by id. What isn't one is dropped."""
    out = {}
    for g in value if isinstance(value, list) else []:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str) or not g["id"]:
            continue
        name, colour = g.get("name"), g.get("colour")
        out[g["id"]] = {
            "id": g["id"],
            "name": name[:MOST] if isinstance(name, str) and name.strip() else "Group",
            "colour": colour if type(colour) is int and 0 <= colour < COLOURS else 0,
            "pinned": g.get("pinned") is True,
            "collapsed": g.get("collapsed") is True,
        }
    return out


def of(tabs):
    """The groups of these tabs, in their order."""
    return list(dict.fromkeys(t.group for t in tabs if t.group is not None))


def by_site(tabs, site):
    """[(the site, its group or None, the loose tabs that go in it)]: two or
    more loose tabs of one site, or any of a site that has its group.
    `site(tab)`: its name, or None for a tab that stays out."""
    loose, have = {}, {g.name: g for g in of(tabs) if not g.pinned}
    for t in tabs:
        name = site(t) if t.group is None and not t.pinned else None
        if name:
            loose.setdefault(name, []).append(t)
    return [(name, have.get(name), ts) for name, ts in loose.items() if name in have or len(ts) > 1]


def pins(tabs):
    return sum(1 for t in tabs if t.pinned)


def together(tabs):
    """The tabs with the two of each split next to each other, in its order."""
    return list(dict.fromkeys(x for t in tabs for x in t.both))


def arranged(tabs):
    """Loose pins, folders, then the rest, with each group's tabs together
    where its first one is."""
    out, seen = [], set()
    for t in sorted(tabs, key=lambda t: 2 if not t.pinned else 1 if t.group is not None else 0):
        if t.group is None:
            out.append(t)
        elif t.group not in seen:
            seen.add(t.group)
            out += [x for x in tabs if x.group is t.group]
    return out


def lines(tabs, active):
    """What the column's rows show: headings (Group) and tabs. A folded group
    still shows the tab in front, and the one beside it."""
    out, last = [], None
    for t in tabs:
        g = t.group
        if g is None and t.pinned:
            continue  # a square
        if g is not None and g is not last:
            out.append(g)
        last = g
        if g is None or not g.collapsed or active in t.both:
            out.append(t)
    return out


# -- moving a tab: each gives the row's new order. The two of a split go as one. --

def put(tabs, tab, index):
    """`tab` at `index` among the others: after the pins, unless it is one."""
    if tab.pair is not None:
        index -= tab.pair.other(tab) in [t for t in tabs if t is not tab][:index]
    rest = [t for t in tabs if t not in tab.both]
    at = max(0 if tab.pinned else pins(rest), min(index, len(rest)))
    if 0 < at < len(rest) and rest[at].pair is not None and rest[at].pair is rest[at - 1].pair:
        at += 1  # not between two that are together
    return [*rest[:at], *tab.both, *rest[at:]]


def put_out(tabs, tab):
    """`tab` out of its group, to just after it. From a folder it's a square again."""
    group = tab.group
    for t in tab.both:
        t.group = None
    rest = [t for t in tabs if t not in tab.both]
    last = [i for i, t in enumerate(rest) if t.group is group]
    at = last[-1] + 1 if last else 0 if tab.pinned else pins(rest)
    return [*rest[:at], *tab.both, *rest[at:]]


def moved(tabs, group, before):
    """The whole group, to where the tab `before` is, or its group; None: last."""
    moving = [t for t in tabs if t.group is group]
    rest = [t for t in tabs if t.group is not group]
    if before is None:
        return rest + moving
    front = [i for i, t in enumerate(tabs) if t in before.both or (before.group is not None and t.group is before.group)]
    # Dragged down, it goes past what it's dropped on; up, before it.
    down = tabs.index(moving[0]) < front[0]
    at = rest.index(tabs[front[-1] if down else front[0]]) + down
    return rest[:at] + moving + rest[at:]


def stepped(tabs, tab, step):
    """`tab` one place up or down: past one tab (or both of a split), into a
    group at its near end or out of it, or past one that's folded. None if
    there is nowhere to go."""
    items = list(dict.fromkeys(tuple(t.both) for t in tabs))
    i = items.index(tuple(tab.both))
    j = i + step
    beyond = items[j][0] if 0 <= j < len(items) and not items[j][0].pinned else None
    if tab.group is not None and (beyond is None or beyond.group is not tab.group):
        for x in tab.both:
            x.group = None  # at its end: out of the group, and no further
        return tabs
    if beyond is None:
        return None
    if beyond.group is tab.group:
        items[i], items[j] = items[j], items[i]
        return [x for item in items for x in item]
    if not beyond.group.collapsed:
        for x in tab.both:
            x.group = beyond.group
        return tabs
    rest = [x for x in tabs if x not in tab.both]
    past = [n for n, x in enumerate(rest) if x.group is beyond.group]
    at = past[-1] + 1 if step > 0 else past[0]
    return [*rest[:at], *tab.both, *rest[at:]]
