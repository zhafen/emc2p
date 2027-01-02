"""The rules of the tree builder's page (tree_builder.html) in Python: what stands, what lies in the pile,
what a move does to the saved progress, and how far off a wrong place is.

:class:`Game` works on the data of a built page and on the progress that the page keeps, in the form the page
keeps it in, so either can carry on where the other left off. The script of the page is the reference.
tests/test_tree_games/test_moves.py plays the same moves in both and compares.

Components
----------
- how: How does a program without a browser know what a move does to the tree?
- how_parent: emc2p_tree_builder
"""

from __future__ import annotations

CODE = {"function", "class", "variable", "call"}
BLANK = dict(v={}, repo=None, limb={}, focus={}, f={}, e={}, m={}, seed={}, w={}, x={}, d=None)  # the progress of a new game, as in the page
VERDICT = dict(under="further out along this branch.", over="back toward the trunk from here.",
               twig="a neighbour of here.", far="elsewhere on the tree.")


class Game:
    """One repository's tree and the player's progress on it: the one that ``repo`` or the progress names, else the
    first. ``saved`` is changed in place. Of its entries ``v`` holds where the player grew each branch and ``m`` where
    the player moved a branch that stood from the start; the page's script says what the others are. Two are not
    the page's: ``held``, the branch in hand, and ``log``, the placements in order, for :meth:`undo`.

    ``at`` maps each branch on the tree to the one it grows from, ``todo`` lists the branches there are to grow.
    With ``city`` in the data (:mod:`emc2p.tree_games.city`) those are whole files, which go on ideas and packages only.
    Raises ValueError when the page has no tree.

    Components
    ----------
    - how: How are the built data and the saved progress joined into one position of play?
    - how_parent: emc2p.tree_games.rules
    """

    def __init__(self, data: dict, saved: dict, repo: str | None = None):
        if not data["repos"]:
            raise ValueError("the page has no tree")
        for field, blank in BLANK.items():
            if not saved.get(field):
                saved[field] = type(blank)() if isinstance(blank, dict) else blank
        self.view = next((r for r in data["repos"] if r["name"] == (repo or saved["repo"])), data["repos"][0])
        self.data, self.nodes, self.files, self.saved, review = data, data["nodes"], data["files"], saved, data.get("review")
        self.review, self.pieces = review, review["pieces"] if review else {}
        self.root, self.branches, self.first = self.view["root"], self.view["branches"], self.view["first"]
        self.city = bool(data.get("city"))
        self.key = self.view["name"] + (f"@{review['ref']}" if review else "~city" if self.city else "")
        self.known = set(self.branches)
        stop, stands = set(self.view["stop"]), set(self.view.get("stands", ()))
        self.todo = [p for p in self.branches if p not in self.first and p not in stands and (not review or p in self.pieces)]
        self.grows = set(self.todo)
        self.kids = {x: [] if x in stop else [c for c in self.nodes[x]["c"] if c in self.known] for x in [self.root, *self.branches]}
        self.parents: dict[str, list[str]] = {p: [] for p in self.branches}
        for x, children in self.kids.items():
            for c in children:
                self.parents[c].append(x)
        # A branch that stands in this build but was the player's to grow in an earlier one, and was grown elsewhere, is moved.
        # Entries of branches that changed since are left alone: they count for nothing here, and the page sets them aside.
        store = saved["v"].get(self.key, {})
        for p in (b for b in self.branches if b in stands):
            a = (store.get(self.mark(p)) or {}).get("a")
            if self._spot(a, p) and a not in self.parents[p]:
                saved["m"].setdefault(self.key, {}).setdefault(self.change_mark(p), a)
                del store[self.mark(p)]
        saved["repo"] = self.view["name"]
        self.restore()

    def mark(self, piece: str) -> str:
        """What the place of a branch from the pile is saved under: it changes when the branch does.

        Components
        ----------
        - how: How does a branch whose question changed come back to the pile?
        - how_parent: emc2p.tree_games.rules.Game.restore
        """
        return f"{piece}#{self.pieces.get(piece, {}).get('h') if self.review else self.nodes[piece]['h']}"

    def change_mark(self, branch: str) -> str:
        """What the player's own change to any branch (a move, a wording, a flag) is saved under.

        Components
        ----------
        - how: How is a player's own change tied to one version of a branch?
        - how_parent: emc2p.tree_games.rules.Game.note
        """
        return f"{branch}#{self.nodes[branch]['h']}" + (f"~{self.pieces[branch]['h']}" if branch in self.pieces else "")

    def takes(self, branch: str) -> bool:
        """Whether anything can be put on a branch: in the city only on an idea or a package, so that a building stays whole.

        Components
        ----------
        - how: How is a place for a file told from another file, or from code in one?
        - how_parent: emc2p.tree_games.rules.Game.put
        """
        return not self.city or self.nodes[branch]["k"] == "concept"

    def _spot(self, at: str | None, piece: str) -> bool:
        return at is not None and at != piece and (at == self.root or at in self.known)

    def restore(self) -> None:
        """Grow what the progress records, from the mission out: a branch is on the tree only while the one it was
        grown on is. What is not to grow stands wherever a branch it grows from does, unless the player moved it.

        Components
        ----------
        - how: How is the tree worked out from the saved places?
        - how_parent: emc2p.tree_games.rules.Game
        """
        store, moved = self.saved["v"].get(self.key, {}), self.saved["m"].get(self.key, {})
        want: dict[str, list[str]] = {}
        own = set()
        for p in self.todo:
            entry = store.get(self.mark(p))
            if entry and self._spot(entry.get("a"), p):
                want.setdefault(entry["a"], []).append(p)
        for key, a in moved.items():
            p = key.partition("#")[0]
            if p in self.known and p not in self.grows and key == self.change_mark(p) and self._spot(a, p):
                own.add(p)
                want.setdefault(a, []).append(p)
        self.at: dict[str, str] = {}
        queue = [self.root]
        for x in queue:  # nearest the mission first: a branch with two parents stands on the first
            here = want.get(x, []) + [c for c in self.kids[x] if c not in self.grows and c not in own]
            for p in here:
                if p not in self.at:
                    self.at[p] = x
                    queue.append(p)
        self.waits = self._waits()

    def _waits(self) -> dict[str, str]:
        """For each branch that was grown on one now back in the pile, at any depth, the one in the pile it comes back with.

        Components
        ----------
        - how: How does what grew on a loose branch stay with that branch?
        - how_parent: emc2p.tree_games.rules.Game.restore
        """
        store, moved, seen = self.saved["v"].get(self.key, {}), self.saved["m"].get(self.key, {}), {}

        def base(x: str) -> str | None:
            if self.stands(x):
                return None
            if x in seen:
                return seen[x]
            seen[x] = None
            if x in self.grows:
                a = (store.get(self.mark(x)) or {}).get("a")
                found = (base(a) or x) if self._spot(a, x) and not self.stands(a) else x
            else:
                a = moved.get(self.change_mark(x))
                found = next(filter(None, map(base, [a] if self._spot(a, x) else self.parents.get(x, []))), None)
            seen[x] = found
            return found

        out = {p: base(p) for p in self.todo if p not in self.at}
        return {p: b for p, b in out.items() if b is not None and b != p}

    def stands(self, branch: str) -> bool:
        """Whether a branch is on the tree.

        Components
        ----------
        - how: How is a branch on the tree told from a loose one?
        - how_parent: emc2p.tree_games.rules.Game.restore
        """
        return branch == self.root or branch in self.at

    def pile(self) -> list[str]:
        """The branches that can be picked up. Those that wait on another one of the pile are not among them.

        Components
        ----------
        - how: How are the branches that are free to pick up told from the others?
        - how_parent: emc2p.tree_games.rules.Game
        """
        return [p for p in self.todo if p not in self.at and p not in self.waits]

    def grown(self) -> int:
        """How many of the branches to grow are on the tree.

        Components
        ----------
        - how: How is a player's headway counted?
        - how_parent: emc2p.tree_games.rules.Game.pile
        """
        return sum(p in self.grows for p in self.at)

    def ready(self) -> list[str]:
        """What of the pile has a parent on the tree, within the branch the pile is narrowed to on the page, if any.

        Components
        ----------
        - how: How are the branches found that could go onto the tree right away?
        - how_parent: emc2p.tree_games.rules.Game.pile
        """
        focus = self.saved["focus"].get(self.view["name"])
        below = None
        if focus in self.first:
            below, queue = set(), [focus]
            for x in queue:
                new = [c for c in self.kids[x] if c not in below and c != focus]
                below.update(new)
                queue.extend(new)
        return [p for p in self.pile() if (below is None or p in below) and any(map(self.stands, self.parents[p]))]

    def following(self, last: str | None) -> str | None:
        """The building to pick up after ``last``, in the order of the build and then from its start again, or None
        when all are placed. No test comes before every other file is placed.

        Components
        ----------
        - how: How does a review go through the files in one order, tests last?
        - how_parent: emc2p.tree_games.rules.Game.ready
        """
        pile = self.ready() or self.pile()
        pile = [p for p in pile if "t" not in self.nodes[p]] or pile
        if not pile:
            return None
        rank = {p: i for i, p in enumerate(self.todo)}
        return next((p for p in pile if rank[p] > rank.get(last, -1)), pile[0])

    def tested(self) -> list[tuple[str, int, int]]:
        """What the buildings are, how many of these are placed, and how many there are: the code files, then the test files.

        Components
        ----------
        - how: How does a reviewer know when only tests are left?
        - how_parent: emc2p.tree_games.rules.Game.grown
        """
        parts = [(name, [p for p in self.todo if ("t" in self.nodes[p]) == test]) for name, test in (("code files", False), ("test files", True))]
        return [(name, sum(p in self.at for p in mine), len(mine)) for name, mine in parts]

    def chain(self, branch: str) -> list[str]:
        """The branches from a branch down to the mission, as the tree stands.

        Components
        ----------
        - how: How is the way from a branch to the trunk found?
        - how_parent: emc2p.tree_games.rules.Game.put
        """
        out = []
        while branch in self.at:
            branch = self.at[branch]
            out.append(branch)
        return out

    def more(self, at: str) -> int:
        """How many loose branches the graph has on a branch.

        Components
        ----------
        - how: How does a player learn that a branch is not complete yet?
        - how_parent: emc2p.tree_games.rules.Game.pile
        """
        return sum(c not in self.at and c not in self.waits for c in self.kids[at])

    def _ancestors(self, branch: str) -> set[str]:
        seen, todo = set(), list(self.parents.get(branch, ()))
        while todo:
            if (x := todo.pop()) not in seen:
                seen.add(x)
                todo.extend(self.parents.get(x, ()))
        return seen

    def hint(self, piece: str, at: str) -> str:
        """Where the graph has a branch, as a direction from the place the player chose, never as the place.

        Components
        ----------
        - how: How does a wrong guess help the next guess without giving the place away?
        - how_parent: emc2p.tree_games.rules.Game
        """
        spots = [s for s in self.parents[piece] if self.stands(s)]
        if not spots:
            return "The graph has this on a branch that is still in the pile."
        mine, beside = self._ancestors(at), set(self.parents.get(at, ()))
        found = {"under" if at in self._ancestors(s) else "over" if s in mine else
                 "twig" if beside & set(self.parents.get(s, ())) else "far" for s in spots}
        best = next(how for how in VERDICT if how in found)
        return "The graph has this somewhere else: " + ("further out, on something already grown." if best == "under" and at == self.root else VERDICT[best])

    def put(self, piece: str, at: str) -> None:
        """Grow a branch on another, or move it there with all that hangs on it, whatever the graph says.
        Raises ValueError where nothing can grow: on itself, on what grows from it, on no branch of the tree, or in the city on a building.

        Components
        ----------
        - how: How does a branch get a new place that is kept?
        - how_parent: emc2p.tree_games.rules.Game
        """
        if piece not in self.known or not self._spot(at, piece) or piece in self.chain(at) or not self.takes(at) or self.city and self.nodes[piece]["k"] in CODE:
            raise ValueError("a branch can't grow there")
        bag, key, entry = ("v", self.mark(piece), {"a": at}) if piece in self.grows else ("m", self.change_mark(piece), at)
        if bag == "m" and self.parents[piece] == [at]:
            entry = None  # back where the graph has it, so no longer a move
        before = self.saved[bag].get(self.key, {}).get(key)
        self.write(bag, key, entry)
        self.saved.setdefault("log", []).append([self.key, bag, key, before, entry])
        if self.saved.get("held") == piece:
            self.saved["held"] = None

    def write(self, bag: str, key: str, entry: dict | str | None) -> None:
        """Set or drop one saved place, and grow the tree anew.

        Components
        ----------
        - how: How does one change of a saved place reach the standing tree?
        - how_parent: emc2p.tree_games.rules.Game.put
        """
        mine = self.saved[bag].setdefault(self.key, {})
        if entry is None:
            mine.pop(key, None)
        else:
            mine[key] = entry
        if not mine:
            del self.saved[bag][self.key]
        self.restore()

    def undo(self) -> str | None:
        """Take back the last placement that still holds, and return its branch, or None when there is none.

        Components
        ----------
        - how: How is the latest placement found and taken back?
        - how_parent: emc2p.tree_games.rules.Game.put
        """
        log = self.saved.get("log", [])
        for i in reversed(range(len(log))):
            owner, bag, key, before, after = log[i]
            if owner == self.key:
                del log[i]
                if self.saved[bag].get(owner, {}).get(key) == after:
                    self.write(bag, key, before)
                    return key.partition("#")[0]
        return None

    def title(self, branch: str, own: bool = True) -> str:
        """The words of a branch, which the page shows under its name: the player's wording, its question, or else its name.

        Components
        ----------
        - how: How is a branch worded for a player?
        - how_parent: emc2p.tree_games.rules.Game.note
        """
        node = self.nodes[branch]
        mine = own and self.saved["e"].get(self.key, {}).get(self.change_mark(branch))
        file = self.files[node["f"]] if node["k"] == "module" and "f" in node else None
        return mine or node.get("q") or file or (node["n"] if node["k"] in CODE or node["k"] == "module" else node["n"].replace("_", " "))

    def source(self, branch: str) -> str:
        """The path of the Python file that a branch is, a package by its folder, and empty for a branch that is none.

        Components
        ----------
        - how: How is a file named so that no other file has the same name?
        - how_parent: emc2p.tree_games.rules.Game.note
        """
        node = self.nodes[branch]
        path, entity = (self.files[node["p"][0]], node["p"][1]) if "p" in node else ("", "")
        if not (path.endswith(".py") and entity == path.removesuffix(".py").replace("/", ".")):
            path = self.files[node["f"]] if node["k"] == "module" and "f" in node else ""
        return path.removesuffix("__init__.py") if path.endswith("/__init__.py") else path

    def note(self) -> None:
        """Keep with each change of the player's what the graph says there now, as the page does: once the graph
        has changed there, nothing else knows it.

        Components
        ----------
        - how: How does a player's change stay readable after the graph changes?
        - how_parent: emc2p.tree_games.rules.Game.put
        """
        old, new, name = self.saved["w"].get(self.key, {}), {}, lambda x: self.source(x) or self.nodes[x]["n"]
        moved = [p for p, a in self.at.items() if a not in self.parents[p]]
        for p in dict.fromkeys(moved + [k.partition("#")[0] for bag in "ef" for k in self.saved[bag].get(self.key, {})]):
            if p not in self.parents and p != self.root:
                continue
            node, on = self.nodes[p], self.parents.get(p, [])
            new[p] = dict(k=self.change_mark(p), p=f"{self.files[node['p'][0]]}:{node['p'][1]}" if "p" in node else node["n"],
                          q=self.title(p, own=False), r=[name(x) for x in on], rq=[self.title(x) for x in on])
            if p in moved:
                new[p] |= dict(to=name(self.at[p]), tq=self.title(self.at[p]))
        placed = self.saved["v"].get(self.key, {}).keys() | self.saved["m"].get(self.key, {}).keys()
        for p, was in old.items():  # a moved branch that waits is off the tree, and its move stands. What changed since is the page's to set aside
            if p not in self.known or self.change_mark(p) != was.get("k"):
                new[p] = was
            elif was.get("to") is not None and p not in self.at and placed & {self.mark(p), self.change_mark(p)}:
                new[p] = new.get(p, was) | dict(to=was["to"], tq=was.get("tq"))
        self.saved["w"].pop(self.key, None)
        if new:
            self.saved["w"][self.key] = new
