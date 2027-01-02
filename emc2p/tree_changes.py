"""What changed between two versions of a tree and of the code behind it.

Both pages that show changes read it from here: the change views of the how graph
(:func:`emc2p.entity_graph.diff_trees`, :func:`emc2p.entity_graph.add_inline_diffs`) and the review
builder (:mod:`emc2p.tree_games.build`). :func:`node_changes` says which nodes differ and in what, and
:class:`CodeChanges` which lines differ in each function, class or file. What each page
makes of that, and which node stands for which code, is the page's own business.
Standard library only.

Components
----------
- how: How do all pages that show a difference agree on what differs?
- how_parent: emc2p_change_views
"""

from __future__ import annotations

import ast
import difflib
import re
import subprocess
from pathlib import Path

FIELDS = ("question", "description", "note", "location", "components")  # what of a node is compared, beside its parents
Row = tuple[str, int, int, str]  # of a diff: kind, old line, new line, text (see diff_rows)
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def parents_of(nodes: dict) -> dict[str, list[str]]:
    """The ids of the parents of each node that has any.

    Components
    ----------
    - how: How is the way up found in a tree that only lists children?
    """
    parents: dict[str, list[str]] = {}
    for node_id, node in nodes.items():
        for child in node.get("children", ()):
            if child in nodes:
                parents.setdefault(child, []).append(node_id)
    return parents


def field_value(node: dict, field: str):
    """A node's ``field`` as it is compared: components without their ``_`` keys, or the rows its other fields hold.

    So a component that only moved in its entity's list is no change.

    Components
    ----------
    - how: How do two builds of one tree compare equal when only the bookkeeping differs?
    - how_parent: emc2p.tree_changes.node_changes
    """
    if field != "components":
        return node.get(field) or None
    comps = {t: [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows if not r.get("_in_fields")]
             for t, rows in (node.get("components") or {}).items()}
    return {t: rows for t, rows in comps.items() if rows} or None


def node_changes(old: dict, new: dict) -> dict[str, tuple[str, dict]]:
    """For each node that differs between two trees: ``added``, ``removed`` or ``changed``, and what was before.

    The second is empty but for a changed node, for which it has the old value of each of FIELDS
    that differs (for components the list of changed types) and the ids of the old ``parents`` if those differ.
    Nodes are matched by id, so a renamed or moved file is a removal plus an addition. A different
    ``path`` alone is no change, and neither is a description whose lines only break elsewhere.

    Components
    ----------
    - how: How is each node told to be new, gone, moved or reworded?
    """
    before, after = old["nodes"], new["nodes"]
    above, now_above = parents_of(before), parents_of(after)
    found: dict[str, tuple[str, dict]] = {}
    for i, node in after.items():
        if i not in before:
            found[i] = ("added", {})
            continue
        was: dict = {}
        for field in FIELDS:
            a, b = field_value(before[i], field), field_value(node, field)
            if field == "components":
                a, b = a or {}, b or {}
                if types := sorted(t for t in a.keys() | b.keys() if a.get(t) != b.get(t)):
                    was[field] = types
            elif a != b and not (field == "description" and (a or "").split() == (b or "").split()):
                was[field] = a
        if sorted(above.get(i, ())) != sorted(now_above.get(i, ())):
            was["parents"] = above.get(i, [])
        if was:
            found[i] = ("changed", was)
    return found | {i: ("removed", {}) for i in before if i not in after}


def own_lines(text: str) -> dict[str, dict[int, str]] | None:
    """The lines of each object in a Python file, by qualified name and line number: every function, class
    and method (``Map.nearest``) with its decorators, every name assigned at the top of the file, and the
    file itself under ``""``. A class or the file owns only the lines outside the functions and classes
    defined there, so a change inside a method is the method's and nobody else's. Runs of blank lines
    count as one, since taking a function out leaves a gap. What is defined twice, such as a property and
    its setter, owns the lines of both. None for text that does not parse.

    Components
    ----------
    - how: How is the text that belongs to one function, class or file told apart from the text of the others?
    - how_parent: emc2p.tree_changes.CodeChanges.rows
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    lines, out = text.splitlines(), {}
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    def own(body: list, name: str, start: int, end: int) -> None:
        inner: set[int] = set()
        for child in body:
            if isinstance(child, defs):
                a, b = min([child.lineno, *(d.lineno for d in child.decorator_list)]), child.end_lineno
                inner.update(range(a, b + 1))
                called = f"{name}.{child.name}".lstrip(".")
                if isinstance(child, ast.ClassDef):
                    own(child.body, called, a, b)
                else:
                    out.setdefault(called, {}).update((i, lines[i - 1]) for i in range(a, b + 1))
            elif not name and isinstance(child, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for target in child.targets if isinstance(child, ast.Assign) else [child.target]:
                    if isinstance(target, ast.Name):
                        out.setdefault(target.id, {i: lines[i - 1] for i in range(child.lineno, child.end_lineno + 1)})
        kept, blank = {}, True
        for i in range(start, end + 1):
            if i not in inner:
                line = lines[i - 1].rstrip()
                if line or not blank:
                    kept[i] = line
                blank = not line
        if kept and blank:
            kept.popitem()
        out.setdefault(name, {}).update(kept)

    own(tree.body, "", 1, len(lines))
    return out


def own_sources(text: str) -> dict[str, str] | None:
    """:func:`own_lines` with the lines of each object as one text.

    Components
    ----------
    - how: How is the code of one function had as plain text?
    - how_parent: emc2p.tree_changes.own_lines

        Components
        ----------
        - how: How is a file taken apart only once for all that is defined there?
        - how_parent: emc2p.tree_changes.CodeChanges.rows
        """
    own = own_lines(text)
    return own and {name: "\n".join(lines.values()) for name, lines in own.items()}


def diff_rows(old: dict[int, str] | None, new: dict[int, str] | None, context: int = 2) -> list[Row]:
    """The diff between two texts, each given as lines by line number, or None where there was no such text.

    A row's kind is ``+``, ``-`` or a space as in any diff, ``@`` where a hunk starts, or empty for a remark
    that is no line of a text. The old line of an added line is the one it is put before, and the same goes for
    the new line of a removed one. Around each change stand ``context`` lines. What is all new or all gone has no hunks.

    Components
    ----------
    - how: How does each line of a diff keep the line number in the file?
    - how_parent: emc2p.tree_changes.CodeChanges.rows
    """
    if old is None or new is None:
        return [("+" if old is None else "-", i, i, line) for i, line in ((new if old is None else old) or {}).items()]
    a, b = list(old.values()), list(new.values())
    at_old, at_new = ([*lines, max(lines, default=0) + 1] for lines in (old, new))
    rows: list[Row] = []
    for group in difflib.SequenceMatcher(None, a, b).get_grouped_opcodes(context):
        rows.append(("@", at_old[group[0][1]], at_new[group[0][3]], ""))
        for tag, a1, a2, b1, b2 in group:
            if tag == "equal":
                rows += [(" ", at_old[i], at_new[i - a1 + b1], a[i]) for i in range(a1, a2)]
            else:
                rows += [("-", at_old[i], at_new[b1], a[i]) for i in range(a1, a2)]
                rows += [("+", at_old[a2], at_new[i], b[i]) for i in range(b1, b2)]
    return rows


class CodeChanges:
    """One repository at two versions: which paths differ, and which lines of a file or of one object in it.

    ``old`` is a commit, and ``new`` one too or None for the checkout as it is, with uncommitted work.
    Commits are read with ``git show`` and ``git ls-tree``, so no checkout is touched.

    Components
    ----------
    - how: How are the lines of code found that a commit added or took away?
    """

    def __init__(self, repo: Path, old: str, new: str | None = None):
        self.repo, self._at, self._own, self._rel, self._rows = Path(repo), {False: old, True: new}, {}, {}, {}
        self._there = {now: set(git(self.repo, "ls-tree", "-r", "--name-only", ref).stdout.splitlines()) for now, ref in self._at.items() if ref}
        self._range = [ref for ref in (old, new) if ref]
        self.changed = {*git(self.repo, "diff", "--no-renames", "--name-only", *self._range).stdout.splitlines(), *self._untracked()}

    def _untracked(self, *paths: str) -> list[str]:
        """Files of the checkout that git doesn't know yet; none where two commits are compared.

        Components
        ----------
        - how: How does a file that was never committed still show as new?
        - how_parent: emc2p.tree_changes.CodeChanges.differs
        """
        return [] if self._at[True] else sorted(git(self.repo, "ls-files", "--others", "--exclude-standard", *paths).stdout.splitlines())

    def rel(self, path: str) -> str:
        """A location's file relative to the repository: some locations start with the repository's name, some don't.

        Components
        ----------
        - how: How does a location written with or without the name of the repository lead to one file?
        - how_parent: emc2p.tree_changes.CodeChanges.differs
        """
        if path not in self._rel:
            short = path.removeprefix(self.repo.name + "/")
            self._rel[path] = short if short != path and (self.exists(short) or not self.exists(path)) else path
        return self._rel[path]

    def exists(self, rel: str) -> bool:
        """Whether the file or folder is there in either version.

        Components
        ----------
        - how: How is a path known that only one of two commits has?
        - how_parent: emc2p.tree_changes.CodeChanges.rel
        """
        return (not self._at[True] and (self.repo / rel).exists()) or any(rel in files or any(f.startswith(rel + "/") for f in files) for files in self._there.values())

    def differs(self, rel: str) -> bool:
        """Whether the file, or any file in the folder, differs.

        Components
        ----------
        - how: How is code that stayed the same passed over quickly?
        """
        return rel in self.changed or any(f.startswith(rel.rstrip("/") + "/") for f in self.changed)

    def text(self, rel: str, now: bool) -> str | None:
        """A file's text in the new or the old version, None where it isn't there.

        Components
        ----------
        - how: How is a file read as of a commit that is not checked out?
        - how_parent: emc2p.tree_changes.CodeChanges.own
        """
        if now in self._there:
            return git(self.repo, "show", f"{self._at[now]}:{rel}").stdout if rel in self._there[now] else None
        path = self.repo / rel
        return path.read_text(errors="replace") if path.is_file() else None

    def own(self, rel: str, now: bool) -> dict[str, dict[int, str]] | None:
        """:func:`own_lines` of a file in the new or the old version; an empty dict for a file that isn't there."""
        if (rel, now) not in self._own:
            text = self.text(rel, now)
            self._own[rel, now] = {} if text is None else own_lines(text)
        return self._own[rel, now]

    def name_at(self, rel: str, line: int, now: bool) -> str | None:
        """The qualified name of the function, class or variable that owns a line of a Python file, None for any other line.

        Components
        ----------
        - how: How does a link to a line lead to the object defined there?
        """
        own = (self.own(rel, now) if rel.endswith(".py") else None) or {}
        return next((name for name, lines in own.items() if name and line in lines), None)

    def rows(self, rel: str, name: str, gone: bool = False, context: int = 2) -> list[Row] | None:
        """:func:`diff_rows` of one object of a Python file, found in both versions by its qualified name, which is
        empty for the file's own lines. So one that was renamed is one gone and one new. None where the object is the
        same. With ``gone`` it counts as gone even if its code is still there. Of a file that doesn't parse only the whole can be compared.

        Components
        ----------
        - how: How does the diff of a function stay short when the whole file around that function changes?
        """
        old, new = self.own(rel, False), {} if gone else self.own(rel, True)
        if old is None or new is None:
            texts = (None if name or (now and gone) else self.text(rel, now) for now in (False, True))
            before, after = (None if text is None else dict(enumerate(text.splitlines(), 1)) for text in texts)
        else:
            before, after = old.get(name), new.get(name)
        same = before is after if before is None or after is None else [*before.values()] == [*after.values()]
        return None if same else diff_rows(before, after, context)

    def file_rows(self, rel: str) -> list[Row]:
        """What git says of a file or folder as a whole, in the form of :func:`diff_rows`: the lines of one file, a summary of a folder.

        Components
        ----------
        - how: How is a change shown in what is no Python object?
        """
        if rel not in self._rows:
            self._rows[rel] = self._read_rows(rel)
        return self._rows[rel]

    def _read_rows(self, rel: str) -> list[Row]:
        remark = lambda text: ("", 0, 0, text)
        new, is_file = self._untracked("--", rel), any(rel in files for files in self._there.values()) or self.text(rel, True) is not None
        if not is_file and self.exists(rel):
            stat = git(self.repo, "diff", "--stat=72", *self._range, "--", rel).stdout.splitlines()
            return [remark(line.strip()) for line in stat] + [remark(f"new file: {f}") for f in new]
        if new:
            text = self.text(rel, True) or ""
            return [remark("new file, not text")] if "\0" in text else diff_rows(None, dict(enumerate(text.splitlines(), 1)))
        rows, o, n = [], 0, 0
        for line in git(self.repo, "diff", *self._range, "--", rel).stdout.splitlines():
            kind, text = line[:1], line[1:]
            if hunk := _HUNK.match(line):
                o, n = int(hunk[1]), int(hunk[2])
                rows.append(("@", o, n, ""))
            elif line.startswith("Binary ") or rows and kind == "\\":
                rows.append(remark(line))
            elif rows:
                rows.append((kind, o, n, text))
                o, n = o + (kind != "+"), n + (kind != "-")
        return rows


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    """A git command in ``repo``, run to its end whether or not it fails.

    Components
    ----------
    - how: How is a repository asked about any commit?
    - how_parent: emc2p.tree_changes.CodeChanges.text
    """
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace")
