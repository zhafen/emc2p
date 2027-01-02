"""Build the pages to walk through one branch of this repository, as a tree to grow back.

Usage: uv run python apps/branch_review/build.py [BRANCH] [--out DIR] [--head REF] [--since REF] ...

BRANCH is a key of reviews.yaml, next to this script, by default the first one. Each page starts at
another point and ends at the head of the branch, and "Start from" on each leads to the others.
index.html starts from the ground: the tree builder of emc2p.tree_games, with the whole tree to grow.
review.html is the review builder: the how tree as it was where the branch left its base
stands, and every branch of the tree that differs since then lies in the pile, with a sentence
on what changed and the lines that differ. The pile is in the groups of reviews.yaml, main
features first. There is such a page, grouped by kind and without sentences, for every further
REF too, those under ``starts`` in reviews.yaml and those of ``--since``. On city.html every idea stands
and only whole files are to place. All commits are read from copies of the commits as last fetched, so no checkout
moves. The pages are written into DIR/BRANCH (DIR is build/reviews by default). What reviews.yaml
leaves out, and changed files that no branch of the tree stands for, are printed.

Components
----------
- how: How is a set of code changes laid out for a reader to walk through?
- how_parent: emc2p_review_builder
- source_file: apps/branch_review/reviews.yaml
"""
import argparse
import json
import re
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from emc2p.tree_changes import CodeChanges
from emc2p.tree_games import build as games
from emc2p.tree_games import city
from emc2p.tree_games.pull_request import REST, copy_at

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
HOW = ("docs/how_graph", "py:emc2p", "py:apps", "py:scripts", "py:tests")  # what the how graph of this repository is built from


def git(repo: Path, *args: str) -> str:
    """What a git command prints. Raises CalledProcessError when git fails.

    Components
    ----------
    - how: How are commits and copies obtained?
    - how_parent: apps.branch_review.build.tree_at
    """
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def repo_name(repo: Path) -> str:
    """The name of the folder of the main checkout, also from another worktree: what the tree and the saved progress go by.

    Components
    ----------
    - how: How does a build from any worktree keep the reader's saved progress?
    - how_parent: apps.branch_review.build.tree_at
    """
    return Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent.name


def tree_at(repo: Path, commit: str, beside: Path) -> tuple[Path, dict]:
    """A copy of ``repo`` at ``commit`` in the folder ``beside``, and the how tree of that copy, undocumented code included.

    Components
    ----------
    - how: How is the how tree of any commit built without moving a checkout?
    - how_parent: apps.branch_review.build.gather
    """
    place, out = copy_at(repo, commit, beside, repo_name(repo)), beside / "how.json"
    paths = [("py:" if p.startswith("py:") else "") + f"{place.name}/{p.removeprefix('py:')}" for p in HOW]
    subprocess.run([sys.executable, str(REPO / "apps/entity_graph/build_how_tree.py"), str(out), "--builtins",
                    f"{place.name}/emc2p/builtins", "emc2p_mission", *paths], cwd=beside, check=True, stdout=subprocess.DEVNULL)
    return place, json.loads(out.read_text())


def with_files(how: dict, repo: str, changed: list[str] = (), whole: list[str] = ()) -> dict:
    """The how tree with a root above the mission, and with ``files`` on each branch that stands for
    files: those of its ``source_file`` rows, after its own code where the branch is Python code too.
    A folder stands for the files of ``changed`` in it, so that their lines show, unless ``whole`` names it.

    Components
    ----------
    - how: How does a branch of the tree name everything to compare?
    - how_parent: apps.branch_review.build.gather
    """
    nodes = {i: dict(node) for i, node in how["nodes"].items()}
    for node in nodes.values():
        rows = [row["value"] for row in node.get("components", {}).get("source_file", [])]
        named = [file for row in rows for file in (
            row not in whole and [f for f in changed if f.startswith(row.rstrip("/") + "/")] or [row])]
        source, _, entity = (node.get("path") or "").partition(":")
        if named and source.endswith(".py"):
            module = source.removesuffix(".py").replace("/", ".")
            named.insert(0, f"{source.removeprefix(repo + '/')}::{entity.removeprefix(module).lstrip('.')}")
        if len(named) > 1:
            node["files"] = named
    nodes["games"] = dict(name="how graph", kind="concept", question=None, path=None, location=None, children=[how["root"]])
    return dict(root="games", nodes=nodes)


def add_unplaced(how: dict, old: dict, now: Path, base: str) -> None:
    """Put each changed function or class that has no branch of its own, most of them tests, with
    the branch of the class or file around it, so that every changed line of Python is in some diff.

    Components
    ----------
    - how: How do changed tests and helpers without a branch still reach the reviewer?
    - how_parent: apps.branch_review.build.review
    """
    at = {node["location"]: node for node in how["nodes"].values() if node.get("location")}
    at |= {f"{now.name}/{file.removesuffix('::')}": node for node in how["nodes"].values() for file in node.get("files", ()) if "::" in file}
    placed = at.keys() | {node["location"] for node in old["nodes"].values() if node.get("location")}
    placed |= {f"{now.name}/{file}" for node in how["nodes"].values() for file in node.get("files", ())}
    code = CodeChanges(now, base)
    for rel in sorted(file for file in code.changed if file.endswith(".py")):
        was, new = ({name: [*lines.values()] for name, lines in (code.own(rel, side) or {}).items()} for side in (False, True))
        for name in dict.fromkeys([*new, *was]):
            text, place = "\n".join(new.get(name) or was.get(name) or ()), f"{now.name}/{rel}"
            if not name or was.get(name) == new.get(name) or f"{place}::{name}" in placed or not re.match(r"\s*(@|def |class |async def )", text):
                continue
            above = name.rpartition(".")[0]
            while above and f"{place}::{above}" not in at:
                above = above.rpartition(".")[0]
            node = at.get(f"{place}::{above}" if above else place)
            if node:
                node.setdefault("files", [f"{rel}::{above}"]).append(f"{rel}::{name}")


def find(nodes: dict, key: str) -> str:
    """Id of the branch a key of reviews.yaml means: a name, or the end of a dotted path
    (``registry.Registry.rewind``) where several have that name. Raises ValueError unless exactly one fits.

    Components
    ----------
    - how: How does a short key in the settings point at one branch?
    - how_parent: apps.branch_review.build.review
    """
    ends = {i: (node.get("path") or "").partition(":")[2] for i, node in nodes.items()}
    found = [i for i, end in ends.items() if end == key or end.endswith("." + key)] or [i for i in nodes if nodes[i]["name"] == key]
    if len(found) != 1:
        raise ValueError(f"{len(found)} branches of the tree are called {key}, not one: {[ends[i] for i in found]}")
    return found[0]


def review(one: dict, now: Path, how: dict, old: dict | None, base: str, since: str, changed: list[str], sentences: bool) -> dict:
    """The review builder's data from the commit ``base`` to the copy ``now``, with the how trees of both. With
    ``sentences`` the pile has the groups and sentences of ``one``, and what those leave out is printed.

    Components
    ----------
    - how: How do sentences and groups reach the pile?
    - how_parent: apps.branch_review.build.gather
    """
    how, then = with_files(how, now.name, changed, one.get("folders", ())), old and with_files(old, now.name)
    add_unplaced(how, then or dict(nodes={}), now, base)
    nodes, groups = how["nodes"], one["groups"] if sentences else []
    ids = {find(nodes, key): (group["title"], text) for group in groups for key, text in group["changes"].items()}
    data = games.build_review_data(how, [now], since, then, {now.name: base}, {i: text for i, (_, text) in ids.items()})
    block, titles = data["review"], [group["title"] for group in groups]
    if not sentences:
        return data
    for i, piece in block["pieces"].items():
        piece["g"] = titles.index(ids[i][0]) if i in ids else len(titles)
        if i not in ids:
            print(f"no sentence on what changed: {(nodes[i].get('path') or '').partition(':')[2]}")
    for i in ids.keys() - block["pieces"].keys():
        print(f"has a sentence, but nothing changed: {nodes[i]['name']}")
    block["groups"] = [*titles, REST]
    shown = {item.get("f", "") for items in block["gone"].values() for item in items}
    for node in (nodes[i] for i in block["pieces"]):
        shown |= {file.partition("::")[0] for file in node.get("files") or [node.get("location") or ""]}
    shown = {file.removeprefix(now.name + "/") for file in shown} | shown
    for file in changed:  # what the how graph itself is made of shows as branches that are new, moved or reworded
        if (now / file).is_file() and not (now / file).read_bytes().strip():
            continue
        if not file.startswith(HOW[0]) and not any(file == s or file.startswith(s + "/") for s in shown if s):
            print(f"on no branch: {file}")
    return data


def gather(name: str, one: dict, repo: Path = REPO, since: list[str] = ()) -> list[dict]:
    """The pages of one entry of reviews.yaml, as :func:`emc2p.tree_games.build.write_starts` takes them: from the
    ground, from where the branch left its base, from each ref under ``starts`` and in ``since``, and with every idea
    standing. Only the last has undocumented code, as floors of its files; on the others a change to such code shows
    with what is around it (:func:`add_unplaced`). Raises CalledProcessError for a ref that is no commit.

    Components
    ----------
    - how: How is every start of one branch built from copies of the commits?
    - how_parent: apps.branch_review.build
    """
    head = git(repo, "rev-parse", one["head"])
    base = git(repo, "merge-base", one["base"], head)
    names = {str(ref): text for ref, text in (one.get("starts") or {}).items()}
    names = {base: one["since"]} | names | {ref: ref for ref in since if ref not in names}
    commits = {ref: git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}") for ref in names}
    files = games.start_files(list(names))

    def side(commit: str) -> tuple[Path, dict | None]:
        (beside := Path(tmp).resolve() / commit).mkdir()
        try:
            return tree_at(repo, commit, beside)
        except subprocess.CalledProcessError:
            if commit in (head, base):
                raise
            print(f"no how tree at {commit[:9]}, so only code is compared from there")
            return beside, None

    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
        trees = dict(zip(distinct := dict.fromkeys([head, *commits.values()]), pool.map(side, distinct)))
        now, whole = trees[head]
        trees = {commit: (place, tree and games.documented_tree(tree)) for commit, (place, tree) in trees.items()}
        how = trees[head][1]
        pages = [dict(name=games.GROUND, file=games.LINKS["tree"], title=f"Tree builder: {now.name}",
                      data=games.build_tree_data(with_files(how, now.name), [now]))]
        for ref, text in names.items():
            changed = git(now, "diff", "--no-renames", "--name-only", commits[ref], head).splitlines()
            data = review(one, now, how, trees[commits[ref]][1], commits[ref], text, changed, ref == base)
            data["review"] |= dict(id=f"{now.name}.{name}" + ("" if ref == base else f".{ref}"), title=one["title"])
            pages.append(dict(name=text, file=files[ref], title=one["title"], data=data))
        pages.append(dict(name=city.CITY, file=city.FILE, title=f"City review: {now.name}", data=city.build_city_data(with_files(whole, now.name), [now])))
    return pages


def main(argv: list[str] | None = None) -> None:
    """Write the pages of one review.

    Components
    ----------
    - how: How are the pages of a review written from the command line?
    - how_parent: apps.branch_review.build
    """
    reviews = yaml.safe_load((HERE / "reviews.yaml").read_text())
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("branch", nargs="?", default=next(iter(reviews)), choices=list(reviews))
    parser.add_argument("--out", type=Path, default=REPO / "build/reviews")
    parser.add_argument("--head", metavar="REF", help="the end of the branch, such as HEAD for commits not pushed yet, instead of the one in reviews.yaml")
    parser.add_argument("--since", metavar="REF", action="append", default=[], help="one more commit to start from, beside those in reviews.yaml; can be repeated")
    args = parser.parse_args(argv)
    one = reviews[args.branch] | ({"head": args.head} if args.head else {})
    pages, out = gather(args.branch, one, since=args.since), args.out / args.branch
    out.mkdir(parents=True, exist_ok=True)
    command = shlex.join(["uv", "run", "python", "apps/branch_review/build.py", args.branch, *(part for ref in args.since for part in ("--since", ref)), "--since", "REF"])
    for page, file in zip(pages, games.write_starts(pages, out, games.end_ref(REPO, one["head"]), command)):
        block = page["data"].get("review")
        print(f"wrote {file} ({file.stat().st_size // 1024} kB), from {page['name']}: " + (
            f"{len(block['pieces'])} changed branches, {sum(map(len, block['gone'].values()))} gone" if block
            else city.city_counts(page["data"]) if "city" in page["data"] else f"{len(page['data']['nodes'])} branches"))
        if block and "groups" in block:
            counts = [sum(p["g"] == g for p in block["pieces"].values()) for g in range(len(block["groups"]))]
            print("; ".join(f"{title} {n}" for title, n in zip(block["groups"], counts) if n))


if __name__ == "__main__":
    main()
