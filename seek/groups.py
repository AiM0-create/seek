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
        front = t is active or (t.pair is not None and active in t.pair.tabs)
        if g is None or not g.collapsed or front:
            out.append(t)
    return out
