"""The data of the tree builder's start "The bare city": every idea stands, and the pile holds whole buildings.

An idea is an entity of the how tree that stands for no file and no code (kind ``concept``). A building is a file, or a
folder that one entity stands for, with every function, class and method the graph knows in it. This start is for a code
review, in which placing each function would take too long. The page is the tree builder's and draws the city by default.

The how tree is first rewired so that only two things are left to say: which idea stands on which, and on which
ideas a building belongs. Where the graph says something else, :func:`city_tree` settles it:

- A building whose ``how_parent`` is another file, or code in one, belongs on the nearest idea above that.
- An idea whose parent is a file or code stands on the nearest idea above that.
- Code goes with the file it is written in, also where its ``how_parent`` is elsewhere, and a method with its class.
- A file of which the graph knows only the code is a building too, on the ideas its code is on.
- A building without any idea above belongs on the mission, and so does an idea that nothing else holds up.

Components
----------
- how: How can a whole codebase be placed in one sitting?
- how_parent: emc2p_tree_builder
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from pathlib import Path

from emc2p.tree_changes import own_sources, parents_of
from emc2p.tree_games.build import build_tree_data

CITY = "The bare city"  # the name of this start
FILE = "city.html"  # the page of this start
TEST = re.compile(r"(^|/)tests?/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.\w+$")  # the paths of tests and of what belongs to them


def _path_in(repos: list[Path], path: str) -> str:
    """A path with the repository's name in front, which some locations have and some don't.

    Components
    ----------
    - how: How do locations written with and without a repository name come to agree?
    - how_parent: emc2p.tree_games.city.written_in
    """
    for repo in (Path(repo).resolve() for repo in repos):
        if path.startswith(repo.name + "/") and (repo.parent / path).exists():
            return path
        if (repo / path).exists():
            return f"{repo.name}/{path}"
    return path


def written_in(node: dict, repos: list[Path]) -> tuple[str, str]:
    """The file or folder that an entity stands for or is written in, and the qualified name of the entity there,
    which is empty for the file itself. Both are empty for an idea. A Python entity counts by where its code is, also when a ``source_file``
    of it names another file.

    Components
    ----------
    - how: How is code told from a file, and both from an idea?
    - how_parent: emc2p.tree_games.city.city_tree
    """
    if (node.get("kind") or "concept") == "concept":
        return "", ""
    source, _, entity = (node.get("path") or "").partition(":")
    module = source.removesuffix(".py").replace("/", ".")
    if source.endswith(".py") and (entity == module or entity.startswith(module + ".")):
        return _path_in(repos, source), entity.removeprefix(module).lstrip(".")
    file, _, symbol = (node.get("location") or "").partition("::")
    return _path_in(repos, file), symbol


def _ideas_above(starts: Iterable[str], parents: dict[str, list[str]], ideas: set[str]) -> list[str]:
    """The ideas met first on every way from ``starts`` toward the trunk, ``starts`` among them.

    Components
    ----------
    - how: How does a file on other code still get a place among ideas?
    - how_parent: emc2p.tree_games.city.city_tree
    """
    found, todo = [], list(dict.fromkeys(starts))
    for x in todo:
        if x in ideas:
            found.append(x)
        else:
            todo.extend(p for p in parents.get(x, ()) if p not in todo)
    return found


def _order(names: Iterable[str], file: str, repos: list[Path]) -> list[str]:
    """Qualified names in the order of the file they are in, those not found there last.

    Components
    ----------
    - how: How do floors follow the source from top to bottom?
    - how_parent: emc2p.tree_games.city.city_tree
    """
    path = next((p for repo in repos if (p := Path(repo).resolve().parent / file).is_file()), None)
    there = {name: i for i, name in enumerate(own_sources(path.read_text(errors="replace")) or ())} if path and file.endswith(".py") else {}
    return sorted(names, key=lambda name: (there.get(name, len(there)), name))


def city_tree(how: dict, repos: list[Path]) -> dict:
    """The how tree with ideas on ideas, files on ideas and code in the file it is written in, as the module says.
    Every node keeps its id, so a flag on one means the same as at the other starts.

    Components
    ----------
    - how: How is the how tree rewired so that every file has a place on an idea?
    - how_parent: emc2p.tree_games.city.build_city_data
    """
    root, parents = how["root"], parents_of(how["nodes"])
    nodes = {i: dict(node, children=[]) for i, node in how["nodes"].items()}
    places = {i: written_in(node, repos) for i, node in nodes.items()}
    missions = [c for c in how["nodes"][root]["children"] if c in nodes]
    ideas = {i for i, (file, _) in places.items() if not file and i != root}
    files: dict[str, str] = {}
    code: dict[str, dict[str, str]] = {}
    for i, (file, symbol) in places.items():
        if symbol:
            code.setdefault(file, {})[symbol] = i
        elif file in files:  # two entities for one file: each is a building, and the code is in the first
            nodes[i]["location"] = file
        elif file:
            files[file] = i
            nodes[i]["location"] = file
        if file.endswith(".py") and not symbol:  # also where a ``source_file`` of a module names another file
            nodes[i]["kind"] = "module"
    for file in sorted(code.keys() - files.keys()):
        files[file] = i = hashlib.sha1(f"file {file}".encode()).hexdigest()[:12]
        nodes[i] = dict(name=Path(file).stem, kind="module" if file.endswith(".py") else "file", question=None, description=None, location=file,
                        path=f"{file}:{file.removesuffix('.py').replace('/', '.')}", children=[], components={})
        parents[i] = [p for member in code[file].values() for p in parents.get(member, ())]

    def mission_of(file: str) -> str:
        return next((m for m in missions if (nodes[m].get("path") or "").partition("/")[0] == file.partition("/")[0]), missions[0])

    for i in [*how["nodes"], *(i for i in files.values() if i not in how["nodes"])]:
        if i == root or i in missions or places.get(i, ("", ""))[1]:
            continue
        above = [a for a in _ideas_above(parents.get(i, ()), parents, ideas) if a != i]
        for a in above or [mission_of(places[i][0] if i in places else nodes[i]["location"])]:
            nodes[a]["children"].append(i)
    for file, members in code.items():
        names = _order(members, file, repos)
        for name in names:
            around = name.rpartition(".")[0]
            while around and around not in members:
                around = around.rpartition(".")[0]
            i = members[name]
            if nodes[i].get("kind") not in ("class", "function", "variable", "call"):  # code that names a file with ``source_file`` has the kind of a file
                nodes[i]["kind"] = "class" if name.rpartition(".")[2][:1].isupper() else "function"
            nodes[i]["location"] = f"{file}::{name}"
            nodes[members[around] if around else files[file]]["children"].append(i)
    nodes[root]["children"] = missions
    _hold_up(nodes, ideas, missions)
    return dict(how, nodes=nodes)


def _hold_up(nodes: dict, ideas: set[str], missions: list[str]) -> None:
    """Put each idea that can't be reached from a mission, since ideas there hold up each other, on the first mission.

    Components
    ----------
    - how: How does every idea stand, also when the graph has a loop?
    - how_parent: emc2p.tree_games.city.city_tree
    """
    seen: set[str] = set()

    def reach(x: str) -> None:
        todo = [x]
        while todo:
            if (y := todo.pop()) not in seen:
                seen.add(y)
                todo.extend(nodes[y]["children"])

    for mission in missions:
        reach(mission)
    for i in sorted(ideas):
        if i not in seen:
            nodes[missions[0]]["children"].append(i)
            reach(i)


def build_city_data(how: dict, repos: list[Path]) -> dict:
    """The tree builder's data (:func:`emc2p.tree_games.build.build_tree_data`) for a city in which only the
    buildings are to be placed: ``city`` is true, and in each repository ``first`` and ``stands`` hold all ideas and all code. So the pile holds the files,
    in the order to pick them up: Python files, other files and last the tests, marked ``t``, each by path.

    Components
    ----------
    - how: How are whole files made the only pieces to place?
    - how_parent: emc2p.tree_games.city
    """
    repos = [Path(repo).resolve() for repo in repos]
    data = build_tree_data(city_tree(how, repos), repos)
    nodes, files = data["nodes"], data["files"]
    for node in nodes.values():
        if node["k"] in ("module", "file") and TEST.search(files[node["f"]].partition("/")[2]):
            node["t"] = 1
    for view in data["repos"]:
        kinds: dict[str, list[str]] = {"idea": [], "file": [], "code": []}
        for b in view["branches"]:
            kinds[{"concept": "idea", "module": "file", "file": "file"}.get(nodes[b]["k"], "code")].append(b)
        kinds["file"].sort(key=lambda b: ("t" in nodes[b], nodes[b]["k"] != "module", files[nodes[b]["f"]], b))
        view["first"] = [b for b in view["first"] if b in kinds["idea"]]
        view["branches"] = [*kinds["idea"], *kinds["file"], *kinds["code"]]
        view["stands"] = [b for b in kinds["idea"] if b not in view["first"]] + kinds["code"]
    return data | dict(city=True)


def city_counts(data: dict) -> str:
    """What a build says of this start: the ideas that stand, and the buildings to place, code and tests apart.

    Components
    ----------
    - how: How does whoever builds the city see what there is to place?
    - how_parent: emc2p.tree_games.city.build_city_data
    """
    out = []
    for view in data["repos"]:
        kinds = [(data["nodes"][b]["k"], "t" in data["nodes"][b]) for b in view["branches"]]
        ideas, tests = sum(k == "concept" for k, _ in kinds), sum(t for _, t in kinds)
        code = sum(k in ("module", "file") for k, _ in kinds) - tests
        out.append(f"{view['name']} {ideas + 1} ideas standing, {code} code files and {tests} test files to place")
    return "; ".join(out)
