#!/usr/bin/env python3
"""Build the tree games. The first is the Tree city builder: a one-page browser game in which the how tree is a tree to climb,
every file is a building with its functions as floors, and the player says what each file is for
by building it on the right branch, and then puts each floor in the building it belongs to.

    uv run python -m emc2p.tree_games.build OUT.html HOW.json REPO_DIR [REPO_DIR ...] [--changed BASE]
    uv run python -m emc2p.tree_games.build --both OUT_DIR HOW.json REPO_DIR [REPO_DIR ...] [--since REF] [--since-how OLD.json]

HOW.json is the joined how tree (apps/entity_graph/build_how_tree.py writes it when OUT ends in
``.json``). A REPO_DIR's name is the first part of each ``location`` in the tree (``repo/package/module.py``). With
``--changed BASE`` only the files changed since the git ref BASE are handed out, and every other
file's building stands on its branch already. The page is tree_city.html with the data put in;
the game itself, the judging and the saved progress live there. The tree is drawn by
llw_tree.js, which is put into each page. Standard library only.

With ``--both`` three pages are written into OUT_DIR, each with links to the others: ``index.html``, the
tree builder (tree_builder.html), in which the player grows every branch, twig and bud below a
repository's mission back where each belongs, ``tree_city.html``, the Tree city builder, and ``review.html``, the
review builder. The tree builder is the page a visitor lands on. ``treehouse.html``, the earlier name of the
Tree city builder, is written too and only forwards there.

The review builder is the tree builder's page with other data, for code review: the tree as it was at
a git ref stands, and only what differs since then lies in the pile (:func:`build_review_data`). The
ref is ``--since REF``, by default each repository's ``origin/main``. The code at the ref is read
with ``git show``, so no checkout is touched. The how tree at the ref is passed in as
``--since-how OLD.json``, written by the same command from a checkout of the ref. Without ``--since-how`` only the code is compared.

Components
----------
- how: How is the game of placing files on the how tree put together?
- how_parent: emc2p_tree_city_builder
"""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import html
import json
import re
import subprocess
import sys
from pathlib import Path

from emc2p.tree_games import floors as inside

TEMPLATE = Path(__file__).resolve().with_name("tree_city.html")
TREE_TEMPLATE = TEMPLATE.with_name("tree_builder.html")
DRAWING = TEMPLATE.with_name("llw_tree.js")  # what draws the tree in both pages; goes in where a template says /*LLW*/
# What --both writes, the tree builder first, and the name each page has in the links of the others (<!--OTHER name ... -->).
PAGES = {"index.html": TREE_TEMPLATE, "tree_city.html": TEMPLATE, "review.html": TREE_TEMPLATE}
LINKS = {"tree": "index.html", "city": "tree_city.html", "review": "review.html"}
FORWARDS = {"treehouse.html": "tree_city.html"}  # pages that had another name: the old one leads to the new one
SLICES = 48  # most slices in one silhouette
CODE_KINDS = {"function", "class", "variable", "call"}
MAX_TEXT = 420  # longest description put in the page, in characters; only a first paragraph is used
BRANCH_TEXT, BUD_TEXT = 300, 160  # the same for the tree builder, whose page holds every node: a branch, a bud
DIFF_LINES = (1000, 850, 700, 550, 400, 150, 60, 40, 24, 16, 12, 8, 6)  # most lines of one piece's diff in the review builder: the first that keeps a repository's diffs within its share
DIFF_WIDTH = 160  # longest line of a diff, in characters
DIFF_BUDGET = 720_000  # characters of diff in one page, all repositories together: with them the page stays near 2 MB


def silhouette(path: Path) -> tuple[int, list[int]]:
    """Line count and per-slice widths (longest line in each run of lines) of a text file,
    as the infrastructure tower (apps/infra_tower) draws a column.

    Components
    ----------
    - how: How does a file's text become an outline to draw?
    - how_parent: emc2p.tree_games.build.find_pieces
    """
    lines = path.read_text(errors="replace").expandtabs(4).splitlines() or [""]
    per = max(1, -(-len(lines) // SLICES))
    return len(lines), [max(len(line.rstrip()) for line in lines[i:i + per]) for i in range(0, len(lines), per)]


def changed_files(repo: Path, base: str) -> set[str]:
    """Paths, relative to the repository, that differ from where the checkout left BASE,
    uncommitted edits and new files included.

    Components
    ----------
    - how: How is what differs from a git ref found?
    - how_parent: emc2p.tree_games.build.find_pieces
    """
    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)

    fork = git("merge-base", base, "HEAD")
    start = fork.stdout.strip() if fork.returncode == 0 else base
    diff = git("diff", "--name-only", start)
    if diff.returncode != 0:
        raise SystemExit(f"{repo.name}: cannot compare with {base}: {diff.stderr.strip()}")
    new = git("ls-files", "--others", "--exclude-standard")
    return {line for line in (diff.stdout + new.stdout).splitlines() if line}


def find_pieces(nodes: dict, repos: list[Path], only: dict[str, set[str]] | None = None) -> dict[str, dict]:
    """The blueprints, by node id: one per module node whose file exists in one of the repositories.
    ``only`` maps a repository's name to the relative paths that may become pieces.

    Components
    ----------
    - how: How is a file turned into a blueprint to place?
    - how_parent: tree_games.build
    """
    dirs = {r.name: r for r in repos}
    pieces = {}
    for node_id, node in nodes.items():
        repo, _, rel = (node.get("location") or "").partition("/")
        if node.get("kind") != "module" or repo not in dirs or not (dirs[repo] / rel).is_file():
            continue
        if only is not None and rel not in only.get(repo, ()):
            continue
        lines, shape = silhouette(dirs[repo] / rel)
        piece = dict(file=node["location"], repo=repo, lines=lines, shape=shape,
                     hash=hashlib.sha1(json.dumps([lines, shape]).encode()).hexdigest()[:10],
                     question=node.get("question") or "", description=_clip(node.get("description")))
        if "bookmark" in (node.get("components") or {}):
            piece["mark"] = 1
        if node.get("source_url"):
            piece["url"] = node["source_url"]
        pieces[node_id] = piece
    return pieces


def raise_buildings(how: dict, entries: list[dict], repos: list[Path]) -> None:
    """Add to each entry with a ``file`` what stands inside: ``floors`` (:func:`emc2p.tree_games.floors.cut`),
    with ``q``, the how question the tree records for a function or class, ``over``, how many floors
    were left out, and ``streets``, the files among the entries that the file imports. A field with
    nothing in it is left out.

    Components
    ----------
    - how: How does each building on the page get floors, questions and streets?
    - how_parent: tree_games.floors
    """
    asked = {node["location"]: node["question"] for node in how["nodes"].values()
             if "::" in (node.get("location") or "") and node.get("question")}
    for repo in repos:
        mine = {entry["file"].partition("/")[2]: entry for entry in entries if entry["file"].startswith(repo.name + "/")}
        texts = {rel: (repo / rel).read_text(errors="replace") for rel in mine}
        for rel, to in inside.imports(texts).items():
            mine[rel]["streets"] = [mine[other]["file"] for other in to]
        for rel, entry in mine.items():
            found, over = inside.cut(inside.floors(rel, texts[rel]))
            for floor in found:
                question = asked.get(f"{entry['file']}::{floor['n']}")
                if question:
                    floor["q"] = question
            if found:
                entry["floors"] = found
            if over:
                entry["over"] = over


def _clip(text: str | None, most: int = MAX_TEXT) -> str:
    text = " ".join((text or "").strip().split("\n\n")[0].split())  # the first paragraph says what the thing is
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + " …"


def _parents(nodes: dict) -> dict[str, list[str]]:
    parents: dict[str, list[str]] = {}
    for node_id, node in nodes.items():
        for child in node.get("children", ()):
            if child in nodes:
                parents.setdefault(child, []).append(node_id)
    return parents


def kept_nodes(how: dict, pieces: set[str]) -> set[str]:
    """Ids still reachable from the root when no path may pass through a piece: the pieces and all
    that hangs only beneath them are gone.

    Components
    ----------
    - how: How are the files to place, and everything beneath, taken off the tree?
    - how_parent: emc2p.tree_games.build.build_data
    """
    nodes, kept, todo = how["nodes"], set(), [how["root"]]
    while todo:
        node_id = todo.pop()
        if node_id in kept or node_id in pieces or node_id not in nodes:
            continue
        kept.add(node_id)
        todo.extend(nodes[node_id].get("children", ()))
    return kept


def correct_spots(piece: str, parents: dict[str, list[str]], kept: set[str]) -> list[str]:
    """Where a piece belongs: each recorded parent, or, for a parent that left the board
    (a module under a module), the nearest ancestors that stayed.

    Components
    ----------
    - how: How is the right branch for a file worked out?
    - how_parent: emc2p.tree_games.build.build_data
    """
    spots, seen, todo = [], set(), list(parents.get(piece, ()))
    while todo:
        node_id = todo.pop(0)
        if node_id in seen:
            continue
        seen.add(node_id)
        if node_id in kept:
            spots.append(node_id)
        else:
            todo.extend(parents.get(node_id, ()))
    return spots


def board_tree(how: dict, kept: set[str], spots: set[str], repos: list[Path]) -> dict[str, dict]:
    """The tree the player climbs: of each kept node only what the page shows. Functions, classes and
    variables stay only where a spot or a branch hangs from them. A module that is no piece keeps
    the outline and the floors of its file, to stand as a building already up.

    Components
    ----------
    - how: How is the tree to climb cut down to what the page shows?
    - how_parent: emc2p.tree_games.build.build_data
    """
    nodes, dirs, useful = how["nodes"], {r.name: r for r in repos}, {}

    def is_useful(node_id: str) -> bool:
        if node_id not in useful:
            useful[node_id] = False  # a guard, should the graph ever hold a loop
            useful[node_id] = (nodes[node_id].get("kind") not in CODE_KINDS or node_id in spots
                               or any(is_useful(c) for c in nodes[node_id].get("children", ()) if c in kept))
        return useful[node_id]

    board = {}
    for node_id in kept:
        if not is_useful(node_id):
            continue
        node = nodes[node_id]
        entry = dict(name=node.get("name") or "", kind=node.get("kind") or "concept", question=node.get("question") or "",
                     description=_clip(node.get("description")),
                     children=[c for c in node.get("children", ()) if c in kept and is_useful(c)])
        owner = (node.get("path") or "").partition("/")[0] if "/" in (node.get("path") or "") else ""
        if owner:
            entry["repo"] = owner
        if "bookmark" in (node.get("components") or {}):
            entry["mark"] = 1
        if node.get("location"):
            entry["location"] = node["location"]
        if entry["kind"] == "module":
            repo, _, rel = node["location"].partition("/")
            if repo in dirs and (dirs[repo] / rel).is_file():
                entry["lines"], entry["shape"] = silhouette(dirs[repo] / rel)
                found, _ = inside.cut(inside.floors(rel, (dirs[repo] / rel).read_text(errors="replace")))
                if found:
                    entry["floors"] = found
        board[node_id] = entry
    return board


def repo_views(how: dict, board: dict[str, dict], pieces: list[dict], repos: list[Path]) -> list[dict]:
    """For each repository with pieces, where its game starts and which branches of other
    repositories it shows. The start is the repository's own mission when every spot can be reached
    from there, else the root of the whole tree. Branches of other repositories show only on the way
    to a spot.

    Components
    ----------
    - how: How does each repository get a tree of only the relevant branches?
    - how_parent: emc2p.tree_games.build.build_data
    """
    parents = _parents(board)
    views = []
    for repo in repos:
        mine = [p for p in pieces if p["repo"] == repo.name]
        if not mine:
            continue
        above, todo = set(), [s for p in mine for s in p["spots"]]
        while todo:
            node_id = todo.pop()
            if node_id not in above:
                above.add(node_id)
                todo.extend(parents.get(node_id, ()))
        root = next((c for c in board[how["root"]]["children"] if board[c].get("repo") == repo.name), how["root"])
        below, todo = set(), [root]
        while todo:
            node_id = todo.pop()
            if node_id not in below:
                below.add(node_id)
                todo.extend(board[node_id]["children"])
        if any(s not in below for p in mine for s in p["spots"]):
            root = how["root"]
        else:
            above &= below
        views.append(dict(name=repo.name, root=root,
                          extra=sorted(n for n in above if board[n].get("repo") != repo.name)))
    return views


def build_data(how: dict, repos: list[Path], changed: str | None = None) -> dict:
    """Everything the page needs: the repositories to pick from, the board and the pieces.

    Components
    ----------
    - how: How are the pieces and the tree gathered for the page?
    - how_parent: tree_games.build
    """
    repos = [Path(r).resolve() for r in repos]
    only = {r.name: changed_files(r, changed) for r in repos} if changed else None
    pieces = find_pieces(how["nodes"], repos, only)
    kept, parents = kept_nodes(how, set(pieces)), _parents(how["nodes"])
    for node_id, piece in pieces.items():
        piece["spots"] = correct_spots(node_id, parents, kept)
    placeable = [p for p in pieces.values() if p["spots"]]
    raise_buildings(how, placeable, repos)
    board = board_tree(how, kept, {s for p in placeable for s in p["spots"]}, repos)
    return dict(repos=repo_views(how, board, placeable, repos), nodes=board,
                pieces=sorted(placeable, key=lambda p: p["file"]), changed=changed)


def tree_branches(nodes: dict, mission: str, stop: set[str]) -> list[str]:
    """Ids of all that grows below a mission, at any depth, down to functions and variables. A node
    in ``stop`` (the mission of another repository) is one branch, and nothing below such a node
    is reached through that node.

    Components
    ----------
    - how: How is everything below a mission gathered into one pile?
    - how_parent: emc2p.tree_games.build.build_tree_data
    """
    found, todo = set(), [mission]
    while todo:
        node_id = todo.pop()
        for child in () if node_id in stop else nodes[node_id].get("children", ()):
            if child in nodes and child != mission and child not in found:
                found.add(child)
                todo.append(child)
    return sorted(found)


def tree_node(node: dict, parents: list[str], files: dict[str, int], bases: dict[str, int]) -> dict:
    """One node as the tree builder's page holds it, under short keys and with empty fields left
    out: n name, k kind, q question, d description, f index of the file, u link to the source as
    index of its start and the rest, p the path of the entity (``file:entity``, what a reader copies
    to point at the node) as index of the file and the entity, c children, h a mark that changes
    with the question or parents, b the text of its ``bookmark`` component, which may be empty.

    Components
    ----------
    - how: How is each branch kept small enough for a page that holds thousands?
    - how_parent: emc2p.tree_games.build.build_tree_data
    """
    kind, name = node.get("kind") or "concept", node.get("name") or ""
    file, _, symbol = (node.get("location") or "").partition("::")
    if kind in CODE_KINDS and symbol.rpartition(".")[2] == name:
        name = symbol  # Map.nearest says more than nearest
    question = node.get("question") or ""
    entry = dict(n=name, k=kind, c=list(node.get("children", ())),
                 h=hashlib.sha1(json.dumps([question, sorted(parents)]).encode()).hexdigest()[:6])
    if question:
        entry["q"] = question
    text = _clip(node.get("description"), BUD_TEXT if kind in CODE_KINDS else BRANCH_TEXT)
    if text:
        entry["d"] = text
    if file:
        entry["f"] = files.setdefault(file, len(files))
    if "bookmark" in (node.get("components") or {}):
        rows = node["components"]["bookmark"] or [{}]
        entry["b"] = _clip(str(rows[0].get("value") or ""))
    source, colon, entity = (node.get("path") or "").partition(":")
    if colon:
        entry["p"] = [files.setdefault(source, len(files)), entity]
    url = node.get("source_url") or ""
    for mark in ("/blob/", "/tree/"):
        start, found, rest = url.partition(mark)
        if found and url.startswith("https://") and "/" in rest:
            commit, _, rest = rest.partition("/")
            entry["u"] = [bases.setdefault(f"{start}{mark}{commit}/", len(bases)), rest]
            break
    return entry


def build_tree_data(how: dict, repos: list[Path], grow: str | None = None) -> dict:
    """Everything the tree builder's page needs. For each repository in the tree, one tree: ``root``
    its mission, ``first`` the mission's children, which stand from the start as the mission does,
    ``branches`` all that grows below the mission at any depth (those of ``first`` among them), and
    ``stop`` the missions of other repositories in reach. Whatever of ``branches`` is not in
    ``first`` is the one pile of the repository. For every node in reach: what :func:`tree_node`
    keeps. A repository's own mission is expanded; another's is one branch.

    ``grow`` names one branch: then the pile of its repository holds only what grows below it, at
    any depth. That branch is ``only``, and all the others that stand are listed in ``stands``.
    Raises ValueError when not exactly one branch has that name.

    Components
    ----------
    - how: How is the how graph made into one pile to grow back for each repository?
    - how_parent: emc2p_tree_builder
    """
    nodes, root = how["nodes"], how["root"]
    missions = [c for c in nodes[root].get("children", ()) if c in nodes]
    owner = {m: (nodes[m].get("path") or "").partition("/")[0] for m in missions}
    views, used = [], set()
    for repo in repos:
        mine = next((m for m in missions if owner[m] == Path(repo).resolve().name), None)
        if mine is None:
            continue
        stop = set(missions) - {mine}
        branches = tree_branches(nodes, mine, stop)
        first = list(dict.fromkeys(c for c in nodes[mine].get("children", ()) if c in nodes and c != mine))
        used.update([mine], branches)
        view = dict(name=owner[mine], root=mine, stop=sorted(stop & set(branches)), first=first, branches=branches)
        named = [b for b in branches if nodes[b]["name"] == grow] if grow else []
        if len(named) > 1:
            raise ValueError(f"{len(named)} branches of {owner[mine]} are named {grow}, not one")
        if named:
            below = set(tree_branches(nodes, named[0], stop))
            view |= dict(only=named[0], stands=[b for b in branches if b not in below and b not in first])
        views.append(view)
    if grow and sum("only" in v for v in views) != 1:
        raise ValueError(f"{sum('only' in v for v in views)} repositories have a branch named {grow}, not one")
    parents, files, bases = _parents(nodes), {}, {}
    packed = {i: tree_node(nodes[i], parents.get(i, []), files, bases) for i in sorted(used)}
    for entry in packed.values():
        entry["c"] = [c for c in entry["c"] if c in packed]
    return dict(repos=views, nodes=packed, files=list(files), bases=list(bases))


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace")


def own_sources(text: str) -> dict[str, str] | None:
    """The text of each object in a Python file, by qualified name: every function, class and method
    (``Map.nearest``) with its decorators, every name assigned at the top of the file, and the file
    itself under ``""``. A class or the file owns only the lines outside the functions and classes
    defined there, so a change inside a method is the method's and nobody else's. Runs of blank lines
    count as one, since taking a function out leaves a gap. None for text that does not parse.

    Components
    ----------
    - how: How is the text that belongs to one function, class or file told apart from the text of the others?
    - how_parent: emc2p.tree_games.build.code_changes
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    lines, out = text.splitlines(), {}
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    def span(node: ast.AST) -> tuple[int, int]:
        return min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", ()))]) - 1, node.end_lineno

    def own(body: list, name: str, start: int, end: int) -> None:
        inner = []
        for child in body:
            if isinstance(child, defs):
                a, b = span(child)
                inner.append((a, b))
                if isinstance(child, ast.ClassDef):
                    own(child.body, f"{name}.{child.name}".lstrip("."), a, b)
                else:
                    out[f"{name}.{child.name}".lstrip(".")] = "\n".join(lines[a:b])
            elif not name and isinstance(child, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for target in child.targets if isinstance(child, ast.Assign) else [child.target]:
                    if isinstance(target, ast.Name):
                        out.setdefault(target.id, "\n".join(lines[child.lineno - 1:child.end_lineno]))
        kept, blank = [], True
        for i in range(start, end):
            if any(a <= i < b for a, b in inner):
                continue
            line = lines[i].rstrip()
            if line or not blank:
                kept.append(line)
            blank = not line
        out[name] = "\n".join(kept).rstrip()

    own(tree.body, "", 0, len(lines))
    return out


def _diff(old: str | None, new: str | None) -> list[str]:
    """Lines of a unified diff without its header. The places in the hunk headers are left out: they
    would count lines of one object's own text, which no reader can look up."""
    if old is None or new is None:
        return [("+" if old is None else "-") + line for line in (new if old is None else old).splitlines()]
    out = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=2)
    return ["@@" if line.startswith("@@") else line for line in list(out)[2:]]


class _Snapshot:
    """One repository compared with a commit: which paths differ, and the text of a file then and now.
    The commit is read with ``git show`` and ``git ls-tree``, so the checkout is never touched.

    Components
    ----------
    - how: How is a file read as of a commit that is not checked out?
    - how_parent: emc2p.tree_games.build.code_changes
    """

    def __init__(self, repo: Path, commit: str):
        self.repo, self.commit, self._sources, self._rel = repo, commit, {}, {}
        self.then = set(_git(repo, "ls-tree", "-r", "--name-only", commit).stdout.splitlines())
        names = _git(repo, "diff", "--name-only", commit).stdout + _git(repo, "ls-files", "--others", "--exclude-standard").stdout
        self.changed = {line for line in names.splitlines() if line}

    def rel(self, path: str) -> str:
        """A location's file relative to the repository: some locations start with the repository's name, some don't."""
        if path not in self._rel:
            short = path.removeprefix(self.repo.name + "/")
            self._rel[path] = short if short != path and (self.exists(short) or not self.exists(path)) else path
        return self._rel[path]

    def exists(self, rel: str) -> bool:
        return (self.repo / rel).exists() or rel in self.then or any(f.startswith(rel + "/") for f in self.then)

    def differs(self, rel: str) -> bool:
        return rel in self.changed or any(f.startswith(rel.rstrip("/") + "/") for f in self.changed)

    def text(self, rel: str, now: bool) -> str | None:
        if now:
            path = self.repo / rel
            return path.read_text(errors="replace") if path.is_file() else None
        return _git(self.repo, "show", f"{self.commit}:{rel}").stdout if rel in self.then else None

    def sources(self, rel: str, now: bool) -> dict[str, str] | None:
        """:func:`own_sources` of a file then or now; an empty dict for a file that isn't there."""
        if (rel, now) not in self._sources:
            text = self.text(rel, now)
            self._sources[rel, now] = {} if text is None else own_sources(text)
        return self._sources[rel, now]

    def file_diff(self, rel: str) -> list[str]:
        """What git says of a file or folder that is no Python object: the lines of one file, a summary of a folder."""
        new = sorted(f for f in _git(self.repo, "ls-files", "--others", "--exclude-standard", "--", rel).stdout.splitlines() if f)
        if (self.repo / rel).is_dir() or (rel not in self.then and self.exists(rel) and not (self.repo / rel).is_file()):
            stat = _git(self.repo, "diff", "--stat=72", self.commit, "--", rel).stdout.splitlines()
            return [line.strip() for line in stat] + [f"new file: {f}" for f in new]
        if new:
            text = self.text(rel, True) or ""
            return ["new file, not text"] if "\0" in text else _diff(None, text)
        body = _git(self.repo, "diff", self.commit, "--", rel).stdout.splitlines()
        start = next((i for i, line in enumerate(body) if line.startswith(("@@", "Binary "))), len(body))
        return ["@@" if line.startswith("@@") else line for line in body[start:]]


def code_changes(nodes: dict, refs: dict[str, _Snapshot], gone: bool = False) -> dict[str, list[str]]:
    """For each node whose own code differs between a commit and the checkout: the lines of the diff.
    A function, class, method or assigned name is compared by its own text (:func:`own_sources`), found
    by qualified name, so one that was renamed is one gone and one new. Anything else with a location
    (a file or folder that a branch stands for) is compared as git compares the path. A node that stands
    for several things lists them in ``files``, where ``file.py::name`` is one function or class of a
    file and ``file.py::`` the file's own lines outside of those. ``refs`` maps a
    repository's name to its comparison; a node of any other repository has no change. With ``gone``
    the nodes are those of the tree at the commit that the tree now lacks: each gets the text it had.

    Components
    ----------
    - how: How is the code of each branch compared with the code at a git ref?
    - how_parent: emc2p.tree_games.build.build_review_data
    """
    found = {}
    for node_id, node in nodes.items():
        file, _, symbol = (node.get("location") or "").partition("::")
        ref = refs.get(file.partition("/")[0]) or refs.get(_owner(node))  # the graph's repository may not be the code's
        if not file or ref is None:
            continue
        if len(node.get("files", ())) > 1:  # a branch that stands for several files, all in one repository
            lines = []
            for path, mark, owned in (entry.partition("::") for entry in node["files"]):
                rel = ref.rel(path)
                if not gone and not ref.differs(rel):
                    continue
                if mark:
                    before, after = ((ref.sources(rel, now) or {}).get(owned) for now in (False, True))
                    part = _diff(before, None if gone else after) if before != after or gone and before else []
                else:
                    part = ref.file_diff(rel)
                lines += [f"  {rel}{mark and owned and '::' + owned}", *part] if part else []
            if lines or gone:
                found[node_id] = lines
            continue
        rel = ref.rel(file)
        if not gone and not ref.differs(rel):
            continue
        if rel.endswith(".py") and (symbol or node.get("kind") == "module"):
            old, new = ref.sources(rel, False), {} if gone else ref.sources(rel, True)
            if old is None or new is None:  # a file that doesn't parse: only the whole of it can be compared
                old, new = ({} if symbol or (now and gone) else {"": ref.text(rel, now)} for now in (False, True))
            before, after = old.get(symbol), new.get(symbol)
            if before != after:
                found[node_id] = _diff(before, after)
        elif gone or ref.differs(rel):
            lines = ref.file_diff(rel)
            if lines or gone:
                found[node_id] = lines
    return found


def _owner(node: dict) -> str:
    path = node.get("path") or ""
    return path.partition("/")[0] if "/" in path else ""


def how_changes(old: dict, new: dict) -> dict[str, list[str]]:
    """For each node of the new tree that differs from the old tree as a part of the how tree: why.
    ``new`` for a node the old tree lacks, ``moved`` for other parents, ``reworded`` for another
    question, ``described`` for another description. Nodes are matched by id.

    Components
    ----------
    - how: How are the branches found whose question or place differs from an earlier how tree?
    - how_parent: emc2p.tree_games.build.build_review_data
    """
    was, now = _parents(old["nodes"]), _parents(new["nodes"])
    found = {}
    for node_id, node in new["nodes"].items():
        before = old["nodes"].get(node_id)
        if before is None:
            why = ["new"]
        else:
            why = [reason for reason, differs in (
                ("moved", sorted(was.get(node_id, ())) != sorted(now.get(node_id, ()))),
                ("reworded", (before.get("question") or "") != (node.get("question") or "")),
                ("described", " ".join((before.get("description") or "").split()) != " ".join((node.get("description") or "").split())),
            ) if differs]
        if why:
            found[node_id] = why
    return found


def cut_diffs(diffs: dict[str, list[str]], budget: int = DIFF_BUDGET) -> tuple[dict[str, tuple[str, int]], dict]:
    """Each diff as the text the page holds and the number of lines left out, and what was cut in all:
    ``lines`` and ``width``, the caps used, ``pieces``, how many diffs lost lines, ``more``, how many
    lines those lost, and ``size``, the characters kept. Lines are cut to DIFF_WIDTH characters, and
    each diff to the largest of DIFF_LINES with which all of them together fit the budget.

    Components
    ----------
    - how: How are the diffs kept small enough for one page?
    - how_parent: emc2p.tree_games.build.build_review_data
    """
    clip = {i: [line if len(line) <= DIFF_WIDTH else line[:DIFF_WIDTH - 1] + "…" for line in lines] for i, lines in diffs.items()}
    for most in DIFF_LINES:
        size = sum(len(line) + 1 for lines in clip.values() for line in lines[:most])
        if size <= budget:
            break
    out = {i: ("\n".join(lines[:most]), max(0, len(lines) - most)) for i, lines in clip.items()}
    lost = [more for _, more in out.values() if more]
    return out, dict(lines=most, width=DIFF_WIDTH, pieces=len(lost), more=sum(lost), size=size)


def gone_pieces(old: dict, new: dict, names: set[str]) -> dict[str, list[str]]:
    """Ids of the nodes of the old tree that the new tree lacks, by repository, for the repositories
    named, in the order of file and name. Nothing can be hung where such a piece was, so the page
    lists them apart.

    Components
    ----------
    - how: How are the branches found that left the how tree since a git ref?
    - how_parent: emc2p.tree_games.build.build_review_data
    """
    lists: dict[str, list[str]] = {}
    for node_id, node in old["nodes"].items():
        owner = _owner(node)
        if node_id not in new["nodes"] and owner in names:
            lists.setdefault(owner, []).append(node_id)
    key = lambda i: (old["nodes"][i].get("location") or "", old["nodes"][i].get("name") or "", i)
    return {name: sorted(ids, key=key) for name, ids in lists.items()}


def build_review_data(how: dict, repos: list[Path], since: str = "origin/main", old_how: dict | None = None,
                      commits: dict[str, str] | None = None, notes: dict[str, str] | None = None) -> dict:
    """The tree builder's data (:func:`build_tree_data`) with a ``review`` block, which turns the page
    into the review builder: all that is the same as at the git ref ``since`` stands from the start,
    and the pile of a repository holds only the branches that differ. The mission's children stand
    in any case, as in the tree builder; one that differs says so on its row. The block holds:

    ``commits`` names the commit to compare each repository with, where one ref does not fit all of
    them; ``since`` is then only what the page calls that time. A repository without a tree of its
    own is compared too: its code is what branches of another repository's tree stand for.
    ``notes`` says in words what changed, per node that differs; the page shows it above the diff.

    - ``ref``, and ``how``: whether a how tree of that time was given (``old_how``). Without one only code is compared.
    - ``repos``: per repository the ``commit`` the ref names there and ``cut``, what :func:`cut_diffs`
      left out of its diffs, or a ``note`` where the ref names no commit. Such a repository has
      nothing in its pile. The repository with the least to show is cut first and passes on what
      it leaves of its share of DIFF_BUDGET, so a small change keeps long diffs beside a huge one.
    - ``pieces``: per node that differs, ``r`` the reasons (``new``, ``moved``, ``reworded``,
      ``described`` from :func:`how_changes`; ``code`` from :func:`code_changes`), ``h`` a mark of all
      of that and the diff, ``x`` the diff and ``m`` the lines left out of it, ``was`` the old parents
      of a moved piece that the page knows, ``wq`` the old question of a reworded piece, ``s`` its note.
      A note is no part of the mark, so rewording one takes no progress away.
    - ``gone``: per repository, the pieces that are no longer in the tree, each with its old name,
      question, description, file and parent, and the text it had.

    A caller may add ``id``, which keeps the progress of this review apart from that of any other
    page at the same address, and ``groups``, the titles under which the pile lists its pieces instead
    of by kind, with the index of the title as ``g`` of each piece.

    Components
    ----------
    - how: How is the tree at a git ref made the start of a review of every later change?
    - how_parent: emc2p_review_builder
    """
    data = build_tree_data(how, repos)
    dirs = {Path(r).resolve().name: Path(r).resolve() for r in repos}
    refs, about = {}, {}
    for name in dirs:
        found = _git(dirs[name], "rev-parse", "--verify", "--quiet", f"{(commits or {}).get(name, since)}^{{commit}}")
        if found.returncode == 0 and found.stdout.strip():
            refs[name] = _Snapshot(dirs[name], found.stdout.strip())
            about[name] = dict(commit=found.stdout.strip()[:9])
        else:
            about[name] = dict(note=f"{name} has no {since} to compare with, so the whole tree stands and nothing is in the pile.")
    old = old_how or how
    reasons = {i: why for i, why in how_changes(old, how).items() if _owner(how["nodes"][i]) in refs}
    code = code_changes(how["nodes"], refs)
    for node_id, lines in code.items():
        why = reasons.setdefault(node_id, [])
        if "new" not in why:
            # Without a how tree of that time, code that the ref lacks is all that tells a new piece.
            why.append("new" if not old_how and lines and all(line.startswith("+") for line in lines) else "code")
    texts = dict(code)
    for node_id, why in reasons.items():  # what was said before, for a piece whose words changed and whose code didn't
        if node_id not in texts and ("reworded" in why or "described" in why):
            before, after = old["nodes"][node_id], how["nodes"][node_id]
            texts[node_id] = [line for field in ("question", "description") if (before.get(field) or "") != (after.get(field) or "")
                              for line in _diff(_wrap(before.get(field)), _wrap(after.get(field)))]
    lost = gone_pieces(old, how, set(refs)) if old_how else {}
    lost_text = code_changes({i: old["nodes"][i] for ids in lost.values() for i in ids}, refs, gone=True)
    by_repo: dict[str, dict] = {name: {} for name in refs}
    for key, node, lines in [(i, how["nodes"][i], t) for i, t in texts.items()] + [("-" + i, old["nodes"][i], t) for i, t in lost_text.items()]:
        if _owner(node) in by_repo and (key.startswith("-") or key in data["nodes"]):
            by_repo[_owner(node)][key] = lines
    cut, budget = {}, DIFF_BUDGET
    for n, name in enumerate(sorted(by_repo, key=lambda r: sum(len(line) for lines in by_repo[r].values() for line in lines))):
        part, about[name]["cut"] = cut_diffs(by_repo[name], budget // (len(by_repo) - n))
        budget -= about[name]["cut"].pop("size")
        cut.update(part)
    was, pieces = _parents(old["nodes"]), {}
    for node_id in sorted(set(reasons) & set(data["nodes"])):
        why = [r for r in reasons[node_id] if not (r == "described" and "code" in reasons[node_id])]  # the diff shows the new words
        text, more = cut.get(node_id, ("", 0))
        piece = dict(r=why, h=hashlib.sha1(json.dumps([data["nodes"][node_id]["h"], why, texts.get(node_id)]).encode()).hexdigest()[:8])
        if text:
            piece["x"] = text
        if more:
            piece["m"] = more
        if (notes or {}).get(node_id):
            piece["s"] = notes[node_id]
        if "moved" in why:
            piece["was"] = [p for p in was.get(node_id, ()) if p in data["nodes"]]
        if "reworded" in why:
            piece["wq"] = old["nodes"][node_id].get("question") or ""
        pieces[node_id] = piece
    gone = {}
    for name, ids in lost.items():
        gone[name] = []
        for node_id in ids:
            node = old["nodes"][node_id]
            files: dict[str, int] = {}
            entry = tree_node(node, was.get(node_id, []), files, {})
            text, more = cut.get("-" + node_id, ("", 0))
            above = [old["nodes"][p] for p in was.get(node_id, ())]
            item = dict(id=node_id, n=entry["n"], k=entry["k"], q=entry.get("q", ""), d=entry.get("d", ""), f=next(iter(files), ""),
                        under=[p.get("question") or p.get("name") or "" for p in above], x=text, m=more,
                        h=hashlib.sha1(json.dumps([entry["h"], lost_text.get(node_id)]).encode()).hexdigest()[:8])
            gone[name].append({k: v for k, v in item.items() if v or k in ("id", "n", "k", "h")})
    data["review"] = dict(ref=since, how=bool(old_how), repos=about, pieces=pieces, gone=gone)
    return data


def _wrap(text: str | None, width: int = 88) -> str:
    """Text as lines of at most ``width`` characters, so two versions of one paragraph compare by line."""
    lines, line = [], ""
    for word in (text or "").split():
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return "\n".join(lines + [line] if line else lines)


def embed(template: Path, data: dict, out: Path, others: dict[str, str] | None = None, variant: str | None = None,
          title: str | None = None) -> None:
    """Put the data into a template and write the page.

    - ``others`` maps the names of other pages to their file names. A link to another page waits in
      the template in a comment (``<!--OTHER name ... -->``) and is turned on, with the file name as
      its target, when the name is among them; the links to pages not among them are dropped.
    - ``variant`` picks one of the pages a template holds. ``<!--ONLY name ... -->`` is turned on
      in the page of that name and dropped from the others; what stands between ``<!--NOT name-->``
      and ``<!--/NOT-->`` is dropped from the page of that name and stays in the others.
    - ``title`` replaces the name of the page, in its title and its heading.
    - Where the template says ``/*LLW*/``, the code that draws the tree (llw_tree.js) goes in,
      written so that nothing of the code can end the script element.

    Components
    ----------
    - how: How does a template become a page that holds the data?
    - how_parent: emc2p.tree_games.build.main
    """
    # No "<" occurs in the embedded JSON, so nothing in the data can end the script element, open a
    # comment in which the parser would pass over the real end, or read as a page inside the page
    # (a diff of an HTML file holds "<!DOCTYPE html>" and "<head>").
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")
    page = template.read_text()
    page = re.sub(r"<!--ONLY (\w+) (.*?) -->\n?", lambda m: m[2] + "\n" if m[1] == variant else "", page, flags=re.S)
    page = re.sub(r"<!--NOT (\w+)-->(.*?)<!--/NOT-->", lambda m: "" if m[1] == variant else m[2], page, flags=re.S)
    if title:
        name, title = re.search(r"<title>(.*?)</title>", page)[1], html.escape(title)
        page = re.sub(rf"(<title>|</svg>){re.escape(name)}(\s*</)", lambda m: m[1] + title + m[2], page)
    if "/*LLW*/" in page:  # before the data goes in, so no text of the data is taken for the mark
        page = page.replace("/*LLW*/", DRAWING.read_text().replace("</", "<\\/").replace("<!--", "<\\u0021--"))
    if others:
        page = re.sub(r"<!--OTHER (\w+) (.*?) -->", lambda m: re.sub(r'href="[^"]*"', f'href="{others[m[1]]}"', m[2])
                      if m[1] in others else "", page, flags=re.S)
    out.write_text(page.replace("/*DATA*/", text))


def forward(to: str, out: Path) -> None:
    """Write a page that only leads to ``to``, a page beside it: for links to a page that got another name.

    Components
    ----------
    - how: How does a link to a renamed page still lead there?
    - how_parent: emc2p.tree_games.build.main
    """
    title = re.search(r"<title>(.*?)</title>", PAGES[to].read_text())[1]
    out.write_text(f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="0; url={to}">
</head>
<body><p>This page has moved: <a href="{to}">{title}</a></p></body>
</html>
''')


def main(argv: list[str] | None = None) -> None:
    """Read the how tree and the repositories, write the page.

    Components
    ----------
    - how: How is the page written from the command line?
    - how_parent: tree_games.build
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out", type=Path, help="the HTML page to write; with --both, the directory for both pages")
    parser.add_argument("how", type=Path, help="the how tree, as JSON")
    parser.add_argument("repos", type=Path, nargs="+", help="repository directories, named as in the tree")
    parser.add_argument("--changed", metavar="BASE", help="hand out only files changed since this git ref")
    parser.add_argument("--both", action="store_true",
                        help=f"write the tree builder, the Tree city builder and the review builder into the directory OUT, as {', '.join(PAGES)}")
    parser.add_argument("--grow", metavar="NAME",
                        help="with --both: everything stands in the tree builder but what grows below the branch of this name")
    parser.add_argument("--since", metavar="REF", default="origin/main",
                        help="with --both: the git ref whose tree stands at the start of the review builder (default: origin/main)")
    parser.add_argument("--since-how", metavar="OLD.json", type=Path,
                        help="with --both: the how tree as it was at that ref; without it the review builder compares code only")
    args = parser.parse_args(argv)
    how = json.loads(args.how.read_text())
    data = build_data(how, args.repos, args.changed)
    city = args.out / LINKS["city"] if args.both else args.out
    if args.both:
        args.out.mkdir(parents=True, exist_ok=True)
    others = lambda me: {name: file for name, file in LINKS.items() if name != me} if args.both else None
    embed(TEMPLATE, data, city, others("city"))
    by_repo = ", ".join(f"{v['name']} {sum(p['repo'] == v['name'] for p in data['pieces'])}" for v in data["repos"])
    print(f"wrote {city}: {len(data['pieces'])} blueprints ({by_repo}), {sum(len(p.get('floors', ())) for p in data['pieces'])} floors, "
          f"{len(data['nodes'])} branches, {city.stat().st_size // 1024} kB")
    if args.both:
        for old_name, to in FORWARDS.items():
            forward(to, args.out / old_name)
        tree, out = build_tree_data(how, args.repos, args.grow), args.out / LINKS["tree"]
        embed(TREE_TEMPLATE, tree, out, others("tree"))
        pile = lambda v: [b for b in v["branches"] if b not in {*v["first"], *v.get("stands", ())}]
        piles = "; ".join(f"{v['name']} {len(pile(v))}" for v in tree["repos"])
        print(f"wrote {out}: {len(tree['nodes'])} nodes, branches to grow: {piles}, {out.stat().st_size // 1024} kB")
        old = json.loads(args.since_how.read_text()) if args.since_how else None
        review, out = build_review_data(how, args.repos, args.since, old), args.out / LINKS["review"]
        embed(TREE_TEMPLATE, review, out, others("review"), variant="review")
        block = review["review"]
        differs = lambda v: sum(p in block["pieces"] for p in pile(v))
        piles = "; ".join(f"{v['name']} {differs(v)} branches to place, {len(block['gone'].get(v['name'], ()))} gone" for v in review["repos"])
        cuts = "; ".join(f"{name} {a['cut']['lines']} lines, which leaves {a['cut']['more']} lines of {a['cut']['pieces']} branches out"
                         if "cut" in a else f"{name} has no {args.since}" for name, a in block["repos"].items())
        print(f"wrote {out}: since {args.since}{'' if old else ', code only'}: {piles}, {out.stat().st_size // 1024} kB")
        print(f"  a diff is cut to {DIFF_WIDTH} characters a line and to: {cuts}")


if __name__ == "__main__":
    main(sys.argv[1:])
