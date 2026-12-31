"""Build a page to review one branch of this repository, as a tree to grow back.

Usage: uv run python apps/branch_review/build.py [BRANCH] [--out DIR] [--head REF]

BRANCH is a key of reviews.yaml, next to this script, by default the first one. The page is
the review builder of emc2p.tree_games: the how tree as it was where the branch left its base
stands, and every branch of the tree that differs since then lies in the pile, with a sentence
on what changed and the lines that differ. The pile is in the groups of reviews.yaml, main
features first. Both ends are read from copies of the commits as last fetched, so no checkout
moves. DIR/BRANCH/index.html is written (DIR is build/reviews by default). What reviews.yaml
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
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from emc2p.tree_games import build as games

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
HOW = ("docs/how_graph", "py:emc2p", "py:apps", "py:scripts", "py:tests")  # what the how graph of this repository is built from
REST = "Everything else"


def git(repo: Path, *args: str) -> str:
    """What a git command prints. Raises CalledProcessError when git fails.

    Components
    ----------
    - how: How are commits and copies obtained?
    - how_parent: apps.branch_review.build.tree_at
    """
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def tree_at(repo: Path, commit: str, beside: Path) -> tuple[Path, dict]:
    """A copy of ``repo`` at ``commit`` in the folder ``beside``, and the how tree of that copy.

    Components
    ----------
    - how: How is the how tree of any commit built without moving a checkout?
    - how_parent: apps.branch_review.build.gather
    """
    place, out = beside / REPO.name, beside / "how.json"
    git(repo, "clone", "--quiet", "--shared", "--no-checkout", str(repo), str(place))
    git(place, "checkout", "--quiet", "--detach", commit)
    git(place, "remote", "set-url", "origin", git(repo, "remote", "get-url", "origin"))  # links lead to GitHub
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
    - how_parent: apps.branch_review.build.gather
    """
    at = {node["location"]: node for node in how["nodes"].values() if node.get("location")}
    at |= {f"{now.name}/{file.removesuffix('::')}": node for node in how["nodes"].values() for file in node.get("files", ()) if "::" in file}
    placed = at.keys() | {node["location"] for node in old["nodes"].values() if node.get("location")}
    placed |= {f"{now.name}/{file}" for node in how["nodes"].values() for file in node.get("files", ())}
    snapshot = games._Snapshot(now, base)
    for rel in sorted(file for file in snapshot.changed if file.endswith(".py")):
        was, new = (snapshot.sources(rel, now=side) or {} for side in (False, True))
        for name in dict.fromkeys([*new, *was]):
            text, place = new.get(name) or was.get(name) or "", f"{now.name}/{rel}"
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
    - how_parent: apps.branch_review.build.gather
    """
    ends = {i: (node.get("path") or "").partition(":")[2] for i, node in nodes.items()}
    found = [i for i, end in ends.items() if end == key or end.endswith("." + key)] or [i for i in nodes if nodes[i]["name"] == key]
    if len(found) != 1:
        raise ValueError(f"{len(found)} branches of the tree are called {key}, not one: {[ends[i] for i in found]}")
    return found[0]


def gather(name: str, one: dict, repo: Path = REPO) -> dict:
    """The page's data for one entry of reviews.yaml.

    Components
    ----------
    - how: How do sentences and groups reach the pile?
    - how_parent: apps.branch_review.build
    """
    head = git(repo, "rev-parse", one["head"])
    base = git(repo, "merge-base", one["base"], head)
    with tempfile.TemporaryDirectory() as tmp:
        sides = [Path(tmp).resolve() / side for side in ("old", "new")]
        for side in sides:
            side.mkdir()
        with ThreadPoolExecutor() as both:
            (_, old), (now, how) = both.map(lambda commit, side: tree_at(repo, commit, side), (base, head), sides)
        changed = git(now, "diff", "--no-renames", "--name-only", base, head).splitlines()
        old, how = with_files(old, now.name), with_files(how, now.name, changed, one.get("folders", ()))
        add_unplaced(how, old, now, base)
        ids = {find(how["nodes"], key): (group["title"], text) for group in one["groups"] for key, text in group["changes"].items()}
        data = games.build_review_data(how, [now], one["since"], old, {now.name: base}, {i: text for i, (_, text) in ids.items()})
        empty = {file for file in changed if (now / file).is_file() and not (now / file).read_bytes().strip()}
    block, nodes = data["review"], how["nodes"]
    titles = [group["title"] for group in one["groups"]]
    for i, piece in block["pieces"].items():
        piece["g"] = titles.index(ids[i][0]) if i in ids else len(titles)
        if i not in ids:
            print(f"no sentence on what changed: {(nodes[i].get('path') or '').partition(':')[2]}")
    for i in ids.keys() - block["pieces"].keys():
        print(f"has a sentence, but nothing changed: {nodes[i]['name']}")
    block |= dict(id=f"{now.name}.{name}", title=one["title"], groups=[*titles, REST])
    shown = {item.get("f", "") for items in block["gone"].values() for item in items}
    for node in (nodes[i] for i in block["pieces"]):
        shown |= {file.partition("::")[0] for file in node.get("files") or [node.get("location") or ""]}
    shown = {file.removeprefix(now.name + "/") for file in shown} | shown
    for file in changed:  # what the how graph itself is made of shows as branches that are new, moved or reworded
        if file not in empty and not file.startswith(HOW[0]) and not any(file == s or file.startswith(s + "/") for s in shown if s):
            print(f"on no branch: {file}")
    return data


def main(argv: list[str] | None = None) -> None:
    """Write the page of one review.

    Components
    ----------
    - how: How is the page of a review written from the command line?
    - how_parent: apps.branch_review.build
    """
    reviews = yaml.safe_load((HERE / "reviews.yaml").read_text())
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("branch", nargs="?", default=next(iter(reviews)), choices=list(reviews))
    parser.add_argument("--out", type=Path, default=REPO / "build/reviews")
    parser.add_argument("--head", metavar="REF", help="the end of the branch, such as HEAD for commits not pushed yet, instead of the one in reviews.yaml")
    args = parser.parse_args(argv)
    one = reviews[args.branch] | ({"head": args.head} if args.head else {})
    data, out = gather(args.branch, one), args.out / args.branch / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    games.embed(games.TREE_TEMPLATE, data, out, variant="review", title=one["title"])
    block = data["review"]
    counts = [sum(p["g"] == g for p in block["pieces"].values()) for g in range(len(block["groups"]))]
    print(f"wrote {out} ({out.stat().st_size // 1024} kB): {len(block['pieces'])} changed branches, {sum(map(len, block['gone'].values()))} gone")
    print("; ".join(f"{title} {n}" for title, n in zip(block["groups"], counts) if n))


if __name__ == "__main__":
    main()
