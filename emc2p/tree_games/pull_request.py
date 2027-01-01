"""The review builder's data for one pull request, when the how graph is in one repository and the code in another.

The code is read from the commits of the pull request as last fetched, in copies of the repositories,
so no checkout moves. The tree is the how graph as it is now, since the graph of the time before
may not know the code yet. A branch is new when none of its files were there before.

Components
----------
- how: How are code changes reviewed on a graph that is kept in another repository?
- how_parent: emc2p_review_builder
"""
from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

import yaml

from emc2p.entity_graph.open_branches import _git as git
from emc2p.tree_games import build as games

REST = "Everything else"  # the last heading of a pile in groups


def review_base(repo: Path, reviewed: str, onto: str = "origin/main", head: str = "HEAD") -> str:
    """The commit that the branch at ``head`` started from, whether or not it is merged into ``onto`` since.

    On ``onto`` itself there is no such commit, and it is ``reviewed``, the last commit that was reviewed.

    Components
    ----------
    - how: How is the start of a branch found once the branch is merged?
    - how_parent: emc2p.tree_games.pull_request
    """
    base = git(repo, "merge-base", onto, head)
    if base != git(repo, "rev-parse", head):
        return base
    merges = git(repo, "rev-list", "--first-parent", "--ancestry-path", f"{head}..{onto}").splitlines()
    return git(repo, "merge-base", f"{merges[-1]}^1", head) if merges else git(repo, "rev-parse", reviewed)


def copy_at(repo: Path, commit: str, beside: Path, name: str | None = None) -> Path:
    """A copy of ``repo`` at ``commit`` in the folder ``beside``, under the same name unless ``name`` is another. Nothing is written in ``repo``.

    Components
    ----------
    - how: How is a repository read as of any commit while the checkout stays put?
    - how_parent: emc2p.tree_games.pull_request.pull_request_data
    """
    place = beside / (name or repo.name)
    git(repo, "clone", "--quiet", "--shared", "--no-checkout", str(repo), str(place))
    git(place, "checkout", "--quiet", "--detach", commit)
    git(place, "remote", "set-url", "origin", git(repo, "remote", "get-url", "origin"))  # links lead to GitHub
    return place


def without_new(how: dict, there: set[str]) -> dict:
    """The tree without the branches that stand only for files not in ``there``, the files of the time before.

    Components
    ----------
    - how: How is the tree of the time before worked out from the tree of now?
    - how_parent: emc2p.tree_games.pull_request.pull_request_data
    """
    new = {i for i, node in how["nodes"].items() if node["files"] and not there & set(node["files"])}
    return dict(how, nodes={i: dict(node, children=[c for c in node["children"] if c not in new])
                            for i, node in how["nodes"].items() if i not in new})


def pull_request_data(graph: Path, code: Path, number: int, onto: str, head: str, *, read: Callable[[Path, list[str]], dict],
                      files: Sequence[str], unmerged: str, reviewed: str, notes: dict[str, str] | None = None,
                      groups: Sequence[dict] = ()) -> dict:
    """The review builder's data for the pull request that takes ``head`` into ``onto`` in the repository ``code``.

    The how graph is the manifest ``files`` of the repository ``graph``, as they are now, committed or not. The file
    ``unmerged`` there holds the branches whose files are not on the main branch yet, and one of those is left out
    until all its files are there. ``read`` gets a copy of ``graph``, which has a copy of ``code`` beside it, and
    the manifest files to read there, and returns the tree as :func:`emc2p.tree_games.build.game_tree` makes it.

    ``notes`` says what changed in each branch, by name. With ``groups``, each with a ``title`` and the notes in it
    as ``changes``, the pile has those headings instead of the kinds of branches, and REST for what none of them
    names. ``reviewed`` is as for :func:`review_base`. Changed files that no branch names, and branches without a
    note, are printed. Raises ValueError for a note on a branch in which nothing changed.

    Components
    ----------
    - how: How do the two ends of a pull request become a pile with notes?
    - how_parent: emc2p.tree_games.pull_request
    """
    notes = (notes or {}) | {name: note for group in groups for name, note in group["changes"].items()}
    base, head = review_base(code, reviewed, onto, head), git(code, "rev-parse", head)  # a copy has other names for branches
    changed = git(code, "diff", "--no-renames", "--name-only", base, head).splitlines()
    with tempfile.TemporaryDirectory() as beside:
        beside = Path(beside).resolve()
        repos = [copy_at(graph, "HEAD", beside), copy_at(code, head, beside)]
        for file in files:
            shutil.copy(graph / file, repos[0] / file)
        waiting = yaml.safe_load((graph / unmerged).read_text()) or {}
        named = lambda parts: [part["source_file"].split(":", 1)[1] for part in parts if "source_file" in part]
        waiting = {name: parts for name, parts in waiting.items() if all((repos[1] / file).exists() for file in named(parts))}
        (repos[0] / unmerged).write_text(yaml.safe_dump(waiting, sort_keys=False))
        how = read(repos[0], [*files, unmerged] if waiting else list(files))
        old = without_new(how, {f"{code.name}/{file}" for file in git(code, "ls-tree", "-r", "--name-only", base).splitlines()})
        ids = {node["name"]: i for i, node in how["nodes"].items()}
        data = games.build_review_data(how, repos, f"the start of pull request {number}", old, {
            graph.name: git(repos[0], "rev-parse", "HEAD"), code.name: base}, {ids[name]: note for name, note in notes.items()})
    data["review"]["repos"][graph.name]["commit"] = base[:9]  # the page names the commit of the code, not of the graph
    pieces = data["review"]["pieces"]
    if stray := [name for name in notes if ids[name] not in pieces]:
        raise ValueError(f"nothing changed in {stray}, which a note is on")
    if groups:
        titles = [group["title"] for group in groups]
        of = {ids[name]: g for g, group in enumerate(groups) for name in group["changes"]}
        for i in pieces:
            pieces[i]["g"] = of.get(i, len(titles))
        data["review"]["groups"] = [*titles, REST]
    shown = {file for i in pieces for file in how["nodes"][i]["files"]}
    for file in changed:
        if f"{code.name}/{file}" not in shown:
            print(f"on no branch: {file}")
    for i in pieces:
        if "s" not in pieces[i]:
            print(f"no sentence on what changed: {how['nodes'][i]['name']}")
    return data
