import copy
import random
import unittest

from seek import syncing as S


def bm(id, title, url=None, kids=None):
    return {"id": id, "title": title, "url": url} if kids is None else {"id": id, "title": title, "children": kids}


class Computer:
    def __init__(self, name, tree=()):
        self.name, self.tree, self.base, self.joined, self.out = name, list(tree), {}, (), {}

    def sync(self, others, now):
        theirs = [o.out for o in others if o.out]
        if not self.joined and theirs:
            S.adopt(self.tree, S.grown(S.live(S.merge(*theirs), "bookmarks")))
        self.base = self.out = S.agree({"bookmarks": S.flat(self.tree)}, self.base, self.joined, theirs, self.name, now)
        self.joined = ("bookmarks",)
        self.tree = S.grown(S.live(self.base, "bookmarks"))


def titles(tree):
    return [(n["title"], titles(n["children"])) if "children" in n else n["title"] for n in tree]


class SyncingTests(unittest.TestCase):
    def pair(self):
        a = Computer("a", [bm("1", "News", "https://n/"), bm("f", "Work", kids=[bm("2", "Mail", "https://m/")])])
        b = Computer("b", [bm("9", "Work", kids=[bm("8", "Mail", "https://m/"), bm("7", "Mine", "https://mine/")])])
        a.sync([b], 10)
        b.sync([a], 20)
        a.sync([b], 30)
        return a, b

    def test_joining_loses_and_doubles_nothing(self):
        a, b = self.pair()
        self.assertEqual(titles(a.tree), ["News", ("Work", ["Mail", "Mine"])])
        self.assertEqual(a.tree, b.tree)

    def test_a_flat_tree_grows_back(self):
        a, _b = self.pair()
        self.assertEqual(S.grown(S.flat(a.tree)), a.tree)

    def test_a_deletion_travels_and_the_clock_may_be_behind(self):
        a, b = self.pair()
        a.tree.pop(0)
        a.sync([b], 5)  # behind everything seen
        b.sync([a], 40)
        self.assertEqual(titles(b.tree), [("Work", ["Mail", "Mine"])])

    def test_added_to_a_folder_deleted_meanwhile(self):
        a, b = self.pair()
        a.tree.pop(1)
        b.tree[1]["children"].append(bm("n", "New", "https://new/"))
        b.sync([], 50)
        a.sync([b], 60)
        b.sync([a], 70)
        self.assertEqual(a.tree, b.tree)
        self.assertIn("New", titles(a.tree))

    def test_folders_moved_into_each_other(self):
        items = {"bm:a": {"title": "A", "in": "b"}, "bm:b": {"title": "B", "in": "a"}, "bm:c": {"title": "C", "in": "b", "url": "https://c/"}}
        self.assertEqual(titles(S.grown(items)), [("A", [("B", ["C"])])])

    def test_a_file_that_did_not_read_deletes_nothing(self):
        a = Computer("a", [bm(str(i), str(i), f"https://{i}/") for i in range(6)])
        a.sync([], 1)
        a.tree = []
        a.sync([], 2)
        self.assertEqual(len(a.tree), 6)

    def test_a_kind_switched_on_later_deletes_nothing(self):
        theirs = {"pw:x": ["secret", 5, "b"]}
        base = S.agree({"settings": {"set:t": 1}}, {}, (), [theirs], "a", 10)
        self.assertNotIn("pw:x", base)
        out = S.agree({"settings": {"set:t": 1}, "passwords": {"pw:y": "mine"}}, base, ("settings",), [theirs], "a", 20)
        self.assertEqual(S.live(out, "passwords"), {"pw:x": "secret", "pw:y": "mine"})

    def test_nonsense_is_left_out(self):
        bad = {"a": 1, "b": ["v", float("nan"), "x"], "c": ["v", "1", "x"], "d": ["v", 1, ""], "e": ["v", 1, "x"]}
        self.assertEqual(S.valid(bad), {"e": ["v", 1, "x"]})
        self.assertEqual(S.valid([1]), {})
        self.assertEqual(S.grown({"bm:1": {"title": 3, "url": "javascript:x", "in": "root"}, "order:root": "x", "bm:2": 4}), [])

    def test_everyone_ends_the_same(self):
        r = random.Random(4)
        for _ in range(60):
            some = [Computer(n, [bm(n + str(i), f"{n}{i}", f"https://{i}/") for i in range(3)]) for n in "abc"]
            now = 0
            for step in range(25):
                c, now = r.choice(some), now + r.random() * 10
                flat = [n for n in c.tree]
                do = r.randrange(5)
                if do == 0:
                    c.tree.append(bm(f"{c.name}{step}x", str(step), f"https://{step}x/") if r.random() < .5 else bm(f"{c.name}{step}f", "F", kids=[]))
                elif do == 1 and flat:
                    c.tree.remove(r.choice(flat))
                elif do == 2:
                    r.shuffle(c.tree)
                elif do == 3 and len(flat) > 1:
                    x, into = r.sample(flat, 2)
                    if "children" in into:
                        c.tree.remove(x)
                        into["children"].append(x)
                c.sync([o for o in some if o is not c], now)
            for _again in range(4):
                for c in some:
                    now += 1
                    c.sync([o for o in some if o is not c], now)
            trees = [copy.deepcopy(c.tree) for c in some]
            self.assertEqual(trees[0], trees[1])
            self.assertEqual(trees[1], trees[2])
            before = some[0].out
            some[0].sync(some[1:], now + 1)
            self.assertEqual(some[0].out, before)  # at rest, nothing is written

    def test_history(self):
        a = {"visits": {"u": ["U", 3, 100], "v": ["", 1, 50], "w": ["W", 1, 70]}, "gone": {"w": 70}, "cleared": []}
        b = {"visits": {"u": ["New", 2, 200], "v": ["V", 5, 40]}, "cleared": [[190, 300]], "gone": {}}
        out = S.visits([a, b])
        self.assertEqual(out["visits"], {"v": ["V", 5, 50]})
        self.assertEqual(S.visits([out, a, b]), out)
        self.assertEqual(S.visits([a, {"visits": {"w": ["Again", 1, 90]}}])["visits"]["w"], ["Again", 1, 90])
        self.assertEqual(S.visits([None, {"visits": 3, "gone": [], "cleared": [[1]]}]), {"visits": {}, "gone": {}, "cleared": []})


if __name__ == "__main__":
    unittest.main()
