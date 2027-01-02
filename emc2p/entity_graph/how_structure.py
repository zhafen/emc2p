"""Compare a how graph with the file structure: what a folder or file contains should sit below that folder or file in the graph.

Every folder holding code has an entry in the graph: its ``__init__.py``
module, or an entity naming the folder with ``source_file``. A subfolder, a
file, and a class or function then sit at or below the entry of what
contains them. Ideas may come anywhere in between, so only a container
missing from the path up to the root is a mismatch.

Components
----------
- how: How is the graph compared with where the code lives on disk?
- how_parent: apps.entity_graph.audit_how
"""

from __future__ import annotations

import os
from collections import Counter, defaultdict

from . import _clean, _py_module, _repo_root


def _tree_parents(nodes: dict) -> dict:
    """``{id: [how parents]}`` from the children lists of `nodes`.

    Components
    ----------
    - how_parent: how_structure._at_or_above
    """
    out: dict = defaultdict(list)
    for i, n in nodes.items():
        for c in n["children"]:
            out[c].append(i)
    return out


def _at_or_above(parents: dict, i: str) -> dict:
    """Every entity at or above `i` in the how graph, with the number of steps up to each.

    Components
    ----------
    - how_parent: how_structure.check_structure
    """
    steps, queue = {i: 0}, [i]
    for n in queue:  # grows while it is walked
        for p in parents.get(n, ()):
            if p not in steps:
                steps[p] = steps[n] + 1
                queue.append(p)
    return steps


def _places(registry, nodes: dict) -> tuple[dict, dict]:
    """``({(path, name): {entity ids}}, {path: its repo})``: each folder, file, class and function with an entry in `nodes`.

    A folder or file has an empty name, and a package's ``__init__.py`` is
    its folder. Only paths that exist, inside a git checkout, count.

    Components
    ----------
    - how: How is each entity matched to a folder, file or function on disk?
    - how_parent: how_structure.check_structure
    """
    places: dict = defaultdict(set)
    repo_of: dict = {}

    def add(i, path, name):
        path = os.path.normpath(path)
        root = _repo_root(path)
        if root is None or path == root or not os.path.exists(path):
            return
        if not name and os.path.basename(path) == "__init__.py":
            path = os.path.dirname(path)
        places[path, name].add(i)
        repo_of[path] = root

    defined_in = {}
    for r in registry.get("entity_id").to_pandas().itertuples():
        file = _clean(r.filepath)
        if r.value not in nodes or not file:
            continue
        defined_in[r.value] = os.path.abspath(str(file))
        if str(file).endswith(".py"):
            key = str(r.path).split(":", 1)[-1]
            add(r.value, defined_in[r.value], key[len(_py_module(key, str(file))) + 1:])
    if "source_file" in registry.component_types:
        for row in registry.get("source_file").to_pandas().to_dict("records"):
            i, value = row["entity_id"], _clean(row.get("value"))
            root = _repo_root(defined_in[i]) if value and i in defined_in else None
            if root:
                path, _, name = str(value).partition("::")
                add(i, os.path.join(root, path), name)
    return dict(places), repo_of


def _is_test(rel: str) -> bool:
    """True if the repo-relative path `rel` is in a ``tests`` folder or is a ``test_*`` file.

    Components
    ----------
    - how_parent: how_structure.check_structure
    """
    parts = rel.split("::")[0].split("/")
    return "tests" in parts or parts[-1].startswith("test_")


def _missing_folders(places: dict, repo_of: dict, above) -> list[dict]:
    """The folders that hold something in the how graph but have no entry of their own.

    ``under`` is the deepest entity above every file in the folder: the
    spot for an entry that leaves those files where they are.

    Components
    ----------
    - how: How are folders found that the graph never names?
    - how_parent: how_structure.check_structure
    """
    files: dict = defaultdict(dict)  # folder -> {path: ids}
    for (path, name), ids in places.items():
        if not name:
            folder = os.path.dirname(path)
            while folder != repo_of[path]:
                files[folder][path] = ids
                repo_of.setdefault(folder, repo_of[path])
                folder = os.path.dirname(folder)
    out = []
    for folder in sorted(files):
        if (folder, "") in places:
            continue
        ups = [{a: s for a, s in above(i).items() if s} for ids in files[folder].values() for i in ids]
        shared = set.intersection(*(set(u) for u in ups))
        under = min(shared, key=lambda a: (ups[0][a], a)) if shared else None
        rel = os.path.relpath(folder, repo_of[folder])
        out.append(dict(folder=rel, holds=len(files[folder]), under=under, test=_is_test(rel + "/")))
    return out


def check_structure(registry, tree: dict) -> dict:
    """Return where the how graph `tree` and the folders and files behind it disagree: ``{"missing", "mismatched"}``.

    ``missing`` lists the folders with no entry (`_missing_folders`). Each of
    ``mismatched`` is an entity that isn't below the entry of the nearest
    folder or file containing it that has one. An entity below another
    mismatched one from the same container isn't listed but counted in
    that one's ``inside``, a Counter of the files and functions (classes
    included) that come along, as is all that its own folder or file holds.
    Both lists are worst first.

    Components
    ----------
    - how: How is code found whose parents in the graph leave out the folder or file around the code?
    """
    nodes = tree["nodes"]
    parents = _tree_parents(nodes)
    seen: dict = {}

    def above(i):
        if i not in seen:
            seen[i] = _at_or_above(parents, i)
        return seen[i]

    places, repo_of = _places(registry, nodes)
    missing = _missing_folders(places, repo_of, above)

    def container(path, name):
        spot = path if name else os.path.dirname(path)
        while spot != repo_of[path]:
            if (spot, "") in places:
                return spot
            spot = os.path.dirname(spot)
        return None

    astray: dict = defaultdict(dict)  # container -> {entity: [its places]}
    for (path, name), ids in places.items():
        spot = container(path, name)
        if spot and not any(places[spot, ""] & set(above(i)) for i in ids):
            for i in ids:
                astray[spot].setdefault(i, []).append((path, name))
    mismatched = []
    for spot, found in astray.items():
        for i, own in found.items():
            if any(a in found for a in above(i) if a != i):
                continue
            along = {p for j, ps in found.items() if i in above(j) for p in ps}
            along |= {q for q in places for p, name in along
                      if not name and (q[0] == p or q[0].startswith(p + os.sep))}
            path, name = own[0]
            rel = os.path.relpath(path, repo_of[path]) + (f"::{name}" if name else "")
            kinds = Counter("function" if n else "folder" if os.path.isdir(p) else "file"
                            for p, n in along - set(own))
            mismatched.append(dict(
                id=i, place=rel, kind="function" if name else "folder" if os.path.isdir(path) else "file",
                container=os.path.relpath(spot, repo_of[path]), entry=sorted(places[spot, ""])[0],
                inside=kinds, test=_is_test(rel)))
    missing.sort(key=lambda m: (-m["holds"], m["folder"]))
    mismatched.sort(key=lambda m: (-m["inside"].total(), m["place"]))
    return dict(missing=missing, mismatched=mismatched)


def _how_path(nodes: dict, i: str) -> str:
    """The names from the root of `nodes` down to the parent of `i` (the first one, if several).

    Components
    ----------
    - how_parent: how_structure.structure_lines
    """
    parents, names, seen = _tree_parents(nodes), [], {i}
    while parents.get(i) and parents[i][0] not in seen:
        i = parents[i][0]
        seen.add(i)
        names.append(nodes[i]["name"])
    return " > ".join(reversed(names))


def structure_lines(registry, tree: dict) -> list[str]:
    """What `check_structure` finds, as lines to print: code first, then tests, each worst first.

    Places that leave the same folder or file for the same how parent share
    an entry, so a file with several large groups stands out.

    Components
    ----------
    - how: How are mismatches with the files on disk shown to a reader?
    """
    nodes, found, out = tree["nodes"], check_structure(registry, tree), []
    for title, test in (("code", False), ("tests", True)):
        missing = [m for m in found["missing"] if m["test"] == test]
        out.append(f"== {title}: {len(missing)} folder(s) with no how entry")
        for m in missing:
            under = nodes[m["under"]]["name"] if m["under"] else "nothing"
            out.append(f"{'no_entry':18} {m['folder']} (holds {m['holds']} files and folders): all below {under}")
        groups: dict = defaultdict(list)
        for m in found["mismatched"]:
            if m["test"] == test:
                groups[m["kind"], m["container"], m["entry"], _how_path(nodes, m["id"])].append(m)
        out.append(f"== {title}: {sum(map(len, groups.values()))} place(s) not below what contains them, "
                   f"in {len(groups)} group(s)")
        size = {k: len(ms) + sum(m["inside"].total() for m in ms) for k, ms in groups.items()}
        for k in sorted(groups, key=lambda k: (-size[k], groups[k][0]["place"])):
            kind, container, entry, how = k
            inside = sum((m["inside"] for m in groups[k]), Counter())
            along = ", ".join(f"{n} {what}(s)" for what, n in sorted(inside.items()))
            out.append(f"{'misplaced_' + kind:18} {', '.join(m['place'] for m in groups[k])}"
                       + (f" (with {along})" if along else ""))
            out.append(f"{'':18}   files: {container} = {_how_path(nodes, entry)} > {nodes[entry]['name']}")
            out.append(f"{'':18}   how:   {how}")
    return out
