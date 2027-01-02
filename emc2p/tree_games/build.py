#!/usr/bin/env python3
"""Build the tree games: one-page browser games in which a how tree is grown back, branch by branch.

    uv run python -m emc2p.tree_games.build OUT_DIR HOW.json REPO_DIR [REPO_DIR ...] [--since REF [--since-how OLD.json]] ... [--undocumented]

HOW.json is the joined how tree (apps/entity_graph/build_how_tree.py writes it when OUT ends in
``.json``). A REPO_DIR's name is the first part of each ``location`` in the tree (``repo/package/module.py``).

A page is written into OUT_DIR for each point to start from, and "Start from" on each leads to the others
(:func:`write_starts`): ``index.html``, the tree builder, from the ground, in which the player grows every
branch, twig and bud below a repository's mission back where each belongs, and the review builder for
each ``--since``, ``review.html`` for the first. All are tree_builder.html with
the data put in; the game itself and the saved progress live there. The page draws the tree as a tree or
as a city, with files as buildings, by llw_tree.js, which is put into the page. ``tree_city.html`` and
``treehouse.html``, names of an earlier page that placed files only, are written too and forward to the tree builder.
``city.html`` is one more start, on which every idea stands and only whole files are to place (:mod:`emc2p.tree_games.city`).
Standard library only.

The review builder is the tree builder's page with other data, for code review: the tree as it was at
a git ref stands, and only what differs since then lies in the pile (:func:`build_review_data`). The
ref is ``--since REF``, by default each repository's ``origin/main``; it can be given several times. The code at the ref is read
with ``git show``, so no checkout is touched. The how tree at the ref is passed in as
``--since-how OLD.json``, written by the same command from a checkout of the ref, the first for the
first ``--since`` and so on. Without ``--since-how`` only the code is compared.

Components
----------
- how: How are the pages of the games put together from a how tree and the code?
- how_parent: tree_games.__init__
"""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import html
import json
import re
import shlex
import subprocess
import sys
from itertools import zip_longest
from pathlib import Path

TREE_TEMPLATE = Path(__file__).resolve().with_name("tree_builder.html")
DRAWING = TREE_TEMPLATE.with_name("llw_tree.js")  # what draws the tree; goes in where a template says /*LLW*/
LINKS = {"tree": "index.html", "review": "review.html"}  # the pages, the one to land on first, by the name each has in the links of the other (<!--OTHER name ... -->)
GROUND = "The ground"  # the name of the start at which only the mission and its children stand
FORWARDS = {"tree_city.html": "index.html", "treehouse.html": "index.html"}  # pages that are no more: the old address leads on
CODE_KINDS = {"function", "class", "variable", "call"}
BRANCH_TEXT, BUD_TEXT = 300, 160  # longest description put in the page, in characters, of a branch and of a bud; only a first paragraph is used
MARK_TEXT = 420  # the same for the words of a bookmark
OUTLINE_STEPS, OUTLINE_WIDTH = 12, 90  # the outline of a file, drawn as a building: at most this many steps, and the characters past which a line counts as no longer
DIFF_LINES = (1000, 850, 700, 550, 400, 150, 60, 40, 24, 16, 12, 8, 6)  # most lines of one piece's diff in the review builder: the first that keeps a repository's diffs within its share
DIFF_WIDTH = 160  # longest line of a diff, in characters
DIFF_BUDGET = 720_000  # characters of diff in one page, all repositories together: with them the page stays near 2 MB


def _clip(text: str | None, most: int) -> str:
    text = " ".join((text or "").strip().split("\n\n")[0].split())  # the first paragraph says what the thing is
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + " …"


def _parents(nodes: dict) -> dict[str, list[str]]:
    parents: dict[str, list[str]] = {}
    for node_id, node in nodes.items():
        for child in node.get("children", ()):
            if child in nodes:
                parents.setdefault(child, []).append(node_id)
    return parents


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
        entry["b"] = _clip(str(rows[0].get("value") or ""), MARK_TEXT)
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


def outline(text: str | None) -> list[int] | None:
    """The shape of a text as a code minimap shows it, for a building of that shape: the number of lines, then the
    width of each step from the top down, in characters. A step stands for an equal share of the lines and is as wide
    as the middle one of those that are not blank, but never wider than OUTLINE_WIDTH. None for what has no lines to measure.

    Components
    ----------
    - how: How is the shape of a file kept in a few numbers?
    - how_parent: emc2p.tree_games.build.file_outlines
    """
    lines = [] if not text or "\0" in text else [len(line.expandtabs(4).rstrip()) for line in text.splitlines()]
    if not any(lines):
        return None
    n = len(lines)
    steps = min(n, OUTLINE_STEPS, 2 + n // 10)
    parts = (sorted(filter(None, lines[i * n // steps:(i + 1) * n // steps])) or [0] for i in range(steps))
    return [n, *(min(OUTLINE_WIDTH, part[len(part) // 2]) for part in parts)]


def file_outlines(nodes: dict, packed: dict, repos: list[Path]) -> dict[str, list[int]]:
    """:func:`outline` of each node of the page (``packed``) that the city draws as a building: of its file as it is in the checkout, or of its
    own lines where it is a function, class or variable that hangs on a branch without a file. What has no text to read is left out.

    Components
    ----------
    - how: How does the city get the shape of each building?
    - how_parent: emc2p.tree_games.build.build_tree_data
    """
    texts, owns, found = {}, {}, {}
    loose = {c for node in packed.values() if "f" not in node or "s" in node for c in node["c"]}
    for node_id, entry in packed.items():
        file, _, symbol = (nodes[node_id].get("location") or "").partition("::")
        if not file or entry["k"] in CODE_KINDS and node_id not in loose:  # the others of these are windows
            continue
        if file not in texts:
            path = next((p for repo in repos for p in (Path(repo).parent / file, Path(repo) / file) if p.is_file()), None)
            texts[file] = path and path.read_text(errors="replace")
        text = texts[file]
        if symbol and text:
            if file not in owns:
                owns[file] = own_sources(text) or {}
            text = owns[file].get(symbol)
        shape = outline(text)
        if shape:
            found[node_id] = shape
    return found


def game_tree(tree: dict, graph: str, mission: str) -> dict:
    """A how graph that names its files with ``source_file``, as the games read it, with ``mission`` as the one mission.

    ``tree`` is from ``emc2p.entity_graph.registry_to_tree``, and ``graph`` is the name of the repository the graph
    is in. Paths start with it, and locations with the repository of the file, which a ``source_file`` names before
    a colon (``app:src/main.py``). A branch that names files is of the kind ``file``. One that names none has no
    location, since the graph's own file says nothing of that branch alone. Raises ValueError when not exactly one
    entity is named ``mission``.

    Components
    ----------
    - how: How does a graph kept apart from the code say which files each branch stands for?
    - how_parent: emc2p.tree_games.build.build_tree_data
    """
    nodes = {}
    for i, node in sorted(tree["nodes"].items(), key=lambda item: item[1]["path"] or ""):  # the same order in every build
        files = [row["value"].replace(":", "/", 1) for row in node["components"].get("source_file", [])]
        nodes[i] = dict(name=node["name"], kind="file" if files else "concept", question=node.get("question"),
                        description=node.get("description"), location=files[0] if files else None, files=files,
                        path=f"{graph}/{node['path']}", children=list(node["children"]), source_url=node.get("source_url"))
        if "bookmark" in node["components"]:  # starts bookmarked, as on the Commons page
            nodes[i]["components"] = {"bookmark": node["components"]["bookmark"]}
    found = [i for i, node in nodes.items() if node["name"] == mission]
    if len(found) != 1:
        raise ValueError(f"{len(found)} entities are named {mission}, not one")
    nodes["games"] = dict(name="how graph", kind="concept", question=None, path=None, location=None, files=[], children=found)
    return dict(root="games", nodes=nodes)


def documented_tree(how: dict) -> dict:
    """The how tree without the code nobody has documented (nodes with an ``undocumented`` component), which a
    player has nothing to go by to place. What is documented inside such a class hangs from what holds the class.

    Components
    ----------
    - how: How does the pile stay free of code that asks nothing of a reader?
    - how_parent: emc2p.tree_games.build.main
    """
    nodes = how["nodes"]
    bare = {i for i, node in nodes.items() if "undocumented" in (node.get("components") or {})} - {how["root"]}

    def kept(node_id: str) -> list[str]:
        children = nodes[node_id].get("children", ())
        return list(dict.fromkeys(c for child in children for c in (kept(child) if child in bare else [child])))

    return {**how, "nodes": {i: {**node, "children": kept(i)} for i, node in nodes.items() if i not in bare}}


def build_tree_data(how: dict, repos: list[Path], grow: str | None = None) -> dict:
    """Everything the tree builder's page needs. For each repository in the tree, one tree: ``root``
    its mission, ``first`` the mission's children, which stand from the start as the mission does,
    ``branches`` all that grows below the mission at any depth (those of ``first`` among them), and
    ``stop`` the missions of other repositories in reach. Whatever of ``branches`` is not in
    ``first`` is the one pile of the repository. For every node in reach: what :func:`tree_node`
    keeps, ``s`` where its file is a folder, and ``o``, the :func:`outline` of what the city draws as a building. A repository's own mission is expanded; another's is one branch.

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
    folder = [any(path.is_dir() for repo in repos for path in (Path(repo).parent / file, Path(repo) / file)) for file in files]
    for entry in packed.values():
        entry["c"] = [c for c in entry["c"] if c in packed]
        if "f" in entry and folder[entry["f"]]:
            entry["s"] = 1
    for node_id, shape in file_outlines(nodes, packed, repos).items():
        packed[node_id]["o"] = shape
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
          title: str | None = None, starts: str = "") -> None:
    """Put the data into a template and write the page.

    - ``others`` maps the names of other pages to their file names. A link to another page waits in
      the template in a comment (``<!--OTHER name ... -->``) and is turned on, with the file name as
      its target, when the name is among them; the links to pages not among them are dropped.
    - ``variant`` picks one of the pages a template holds. ``<!--ONLY name ... -->`` is turned on
      in the page of that name and dropped from the others; what stands between ``<!--NOT name-->``, which
      may hold several names, and ``<!--/NOT-->`` is dropped from the pages of those names and stays in the others.
    - ``starts`` is the choice of where the tree starts (:func:`starts_html`), which goes in where the
      template says ``<!--STARTS-->``. Without it the page offers none.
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
    page = re.sub(r"<!--NOT ([\w ]+)-->(.*?)<!--/NOT-->", lambda m: "" if variant in m[1].split() else m[2], page, flags=re.S)
    if title:
        name, title = re.search(r"<title>(.*?)</title>", page)[1], html.escape(title)
        page = re.sub(rf"(<title>|</svg>){re.escape(name)}(\s*</)", lambda m: m[1] + title + m[2], page)
    page = page.replace("<!--STARTS-->", starts)
    if "/*LLW*/" in page:  # before the data goes in, so no text of the data is taken for the mark
        page = page.replace("/*LLW*/", DRAWING.read_text().replace("</", "<\\/").replace("<!--", "<\\u0021--"))
    if others is not None:
        page = re.sub(r"<!--OTHER (\w+) (.*?) -->", lambda m: re.sub(r'href="[^"]*"', f'href="{others[m[1]]}"', m[2])
                      if m[1] in others else "", page, flags=re.S)
    out.write_text(page.replace("/*DATA*/", text))


def start_files(refs: list[str]) -> dict[str, str]:
    """The file of the page for each git ref to start from: LINKS's review page for the first, and one named after the ref for any other.

    Components
    ----------
    - how: How does the page of each start get a separate address?
    - how_parent: emc2p.tree_games.build.write_starts
    """
    files: dict[str, str] = {}
    for ref in dict.fromkeys(refs):
        stem = LINKS["review"].removesuffix(".html") + ("-" + re.sub(r"[^A-Za-z0-9._]+", "-", ref).strip("-") if files else "")
        again = sum(re.fullmatch(re.escape(stem) + r"(~\d+)?\.html", file, re.I) is not None for file in files.values())  # a/b and a-b
        files[ref] = f"{stem}~{again + 1}.html" if again else f"{stem}.html"
    return files


def starts_html(pages: list[dict], here: str, end: str, command: str) -> str:
    """The choice of where the tree starts: each of ``pages`` by its ``name``, as a link to its ``file`` but for the one
    that is ``here``, then the ``end`` that all of them lead up to, and the ``command`` that builds one more.

    Components
    ----------
    - how: How does a player choose between the ground and a git ref to start from?
    - how_parent: emc2p.tree_games.build.write_starts
    """
    items = "".join(f'<li><a href="{html.escape(p["file"])}">{html.escape(p["name"])}</a></li>' if p["file"] != here else
                    f'<li><span aria-current="page">{html.escape(p["name"])}</span></li>' for p in pages)
    return (f'<nav class="starts" aria-label="Start from"><b>Start from</b><ul>{items}</ul><p>Up to {html.escape(end)}. Each start keeps its own progress. Only the starts built into this page are listed.</p>'
            f'<details><summary>Add another</summary><p>Build the pages again with <code>{html.escape(command)}</code>, where REF is a commit, branch or tag.</p></details></nav>')


def write_starts(pages: list[dict], out: Path, end: str, command: str) -> list[Path]:
    """Write one page into ``out`` for each point to start from, every one with the choice between all of them.

    Each of ``pages`` has the ``name`` of the start, the ``file`` to write, the ``data``, from :func:`build_tree_data`,
    :func:`build_review_data` or :func:`emc2p.tree_games.city.build_city_data`, and maybe a ``title``. ``end`` and ``command`` are as for :func:`starts_html`.

    Components
    ----------
    - how: How does one build offer several points to start the tree from?
    - how_parent: emc2p.tree_games.build.main
    """
    for page in pages:
        embed(TREE_TEMPLATE, page["data"], out / page["file"], variant=next((kind for kind in ("review", "city") if kind in page["data"]), None), others={},
              title=page.get("title"), starts=starts_html(pages, page["file"], end, command))
    return [out / page["file"] for page in pages]


def end_ref(repo: Path, ref: str = "HEAD") -> str:
    """What a reader calls a commit: its branch, without the name of the remote, and the short commit. Empty where there is none.

    Components
    ----------
    - how: How does a page say up to which commit the tree goes?
    - how_parent: emc2p.tree_games.build.write_starts
    """
    commit = _git(repo, "rev-parse", "--short", "--verify", "--quiet", f"{ref}^{{commit}}").stdout.strip()
    branch = _git(repo, "rev-parse", "--abbrev-ref", ref).stdout.strip().removeprefix("origin/")
    return commit and (f"{branch} at {commit}" if branch not in ("", "HEAD") else f"commit {commit}")


def forward(to: str, out: Path) -> None:
    """Write a page that only leads to ``to``, the tree builder beside it: for links to a page that is no more.

    Components
    ----------
    - how: How does an old link still lead somewhere?
    - how_parent: emc2p.tree_games.build.main
    """
    title = "Tree builder"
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
    """Read the how tree and the repositories, write a page for each point to start from.

    Components
    ----------
    - how: How is the page written from the command line?
    - how_parent: tree_games.build
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out", type=Path, help=f"the directory for the pages, {', '.join(LINKS.values())} and one more for each further --since")
    parser.add_argument("how", type=Path, help="the how tree, as JSON")
    parser.add_argument("repos", type=Path, nargs="+", help="repository directories, named as in the tree")
    parser.add_argument("--grow", metavar="NAME", help="everything stands in the tree builder but what grows below the branch of this name")
    parser.add_argument("--since", metavar="REF", action="append",
                        help="a git ref whose tree stands at the start of a review builder (default: origin/main); repeat it for more points to start from")
    parser.add_argument("--since-how", metavar="OLD.json", type=Path, action="append", default=[],
                        help="the how tree as it was at that ref, in the order of --since; without it the review builder compares code only")
    parser.add_argument("--undocumented", action="store_true",
                        help="hand out the code without a docstring too, which is otherwise left out of the pages")
    args = parser.parse_args(argv)
    from emc2p.tree_games import city  # which builds on this module
    given = args.since or ["origin/main"]
    if len(args.since_how) > len(given):
        parser.error("there are more --since-how than --since")
    since: dict[str, Path | None] = {}
    for ref, old in zip_longest(given, args.since_how):
        since.setdefault(ref, old)
    pick = (lambda tree: tree) if args.undocumented else documented_tree
    whole = json.loads(args.how.read_text())
    how = pick(whole)
    args.out.mkdir(parents=True, exist_ok=True)
    for old_name, to in FORWARDS.items():
        forward(to, args.out / old_name)
    tree, files = build_tree_data(how, args.repos, args.grow), start_files(given)
    pages = [dict(name=GROUND, file=LINKS["tree"], data=tree)]
    for ref, old in since.items():
        review = build_review_data(how, args.repos, ref, pick(json.loads(old.read_text())) if old else None)
        if ref != given[0]:  # the first keeps its progress where it was when there was only one
            review["review"]["id"] = ref
        pages.append(dict(name=ref, file=files[ref], data=review))
    pages.append(dict(name=city.CITY, file=city.FILE, data=city.build_city_data(whole, args.repos)))
    ends = {Path(repo).resolve().name: end_ref(repo) for repo in args.repos}
    end = ", ".join(f"{name}: {ref}" for name, ref in ends.items() if ref) or "the files as they are"
    command = f"python -m emc2p.tree_games.build … {shlex.join(part for ref in since for part in ('--since', ref))} --since REF"
    outs = write_starts(pages, args.out, end, command)
    pile = lambda v: [b for b in v["branches"] if b not in {*v["first"], *v.get("stands", ())}]
    piles = "; ".join(f"{v['name']} {len(pile(v))}" for v in tree["repos"])
    print(f"wrote {outs[0]}: {len(tree['nodes'])} nodes, branches to grow: {piles}, {outs[0].stat().st_size // 1024} kB")
    if not args.undocumented:
        print(f"  left out: {len(whole['nodes']) - len(how['nodes'])} functions and classes without a docstring (--undocumented hands them out)")
    for (ref, old), page, out in zip(since.items(), pages[1:], outs[1:]):
        review, block = page["data"], page["data"]["review"]
        differs = lambda v: sum(p in block["pieces"] for p in pile(v))
        piles = "; ".join(f"{v['name']} {differs(v)} branches to place, {len(block['gone'].get(v['name'], ()))} gone" for v in review["repos"])
        cuts = "; ".join(f"{name} {a['cut']['lines']} lines, which leaves {a['cut']['more']} lines of {a['cut']['pieces']} branches out"
                         if "cut" in a else f"{name} has no {ref}" for name, a in block["repos"].items())
        print(f"wrote {out}: since {ref}{'' if old else ', code only'}: {piles}, {out.stat().st_size // 1024} kB")
        print(f"  a diff is cut to {DIFF_WIDTH} characters a line and to: {cuts}")
    print(f"wrote {outs[-1]}: {city.city_counts(pages[-1]['data'])}, {outs[-1].stat().st_size // 1024} kB")


if __name__ == "__main__":
    main(sys.argv[1:])
