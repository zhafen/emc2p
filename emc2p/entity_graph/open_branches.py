"""Every branch not yet merged to main, as a tree for the drill-down viewer, with how long each has been open.

Usage: python -m emc2p.entity_graph.open_branches OUT REPO_DIR [REPO_DIR ...] [--no-fetch]

Writes the tree as JSON to OUT: every branch is right below its repository, the
one open longest first, and links to the branches started from its tip. A branch is on the list while origin has it and it holds
commits that origin's default branch doesn't.

Git doesn't record when a branch was made, so a branch counts as open since
the first commit made on it. Commits that it shares with the branch it was
started from, or took in by a merge, don't count. The page works out the lengths of
time when it is read, so they stay right between builds.

Components
----------
- how: How does a reader see what is unfinished, and since when?
- how_parent: emc2p_multi_view_pages
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MOST_COMMITS = 30  # listed on a branch
FACTS = {"last_commit": "last commit", "started_from": "started from", "merged_into": "also merged into"}


def _git(repo: Path, *args: str) -> str:
    """What a git command prints in `repo`, raising RuntimeError with its error when it fails.

    Components
    ----------
    - how: How is history read from a checkout?
    - how_parent: emc2p.entity_graph.open_branches.open_branches
    """
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"git {args[0]} in {repo}: {done.stderr.strip()}")
    return done.stdout.rstrip("\n")


def branch_tips(repo: Path, fetch: bool = True) -> tuple[str, dict[str, str]]:
    """Origin's default branch and the commit each of its branches is at.

    Read from origin itself, fetching the commits, so a branch deleted there
    is not listed. Without `fetch`, what the last fetch left here is used.

    Components
    ----------
    - how: How is work deleted from the remote kept off the list?
    - how_parent: emc2p.entity_graph.open_branches.open_branches
    """
    if fetch:
        _git(repo, "fetch", "--quiet", "origin", "+refs/heads/*:refs/remotes/origin/*")
        listed = _git(repo, "ls-remote", "--symref", "origin", "HEAD", "refs/heads/*")
        head = re.search(r"^ref: refs/heads/(\S+)\tHEAD$", listed, re.M)
        return head[1] if head else "main", {m[2]: m[1] for m in re.finditer(r"^(\w+)\trefs/heads/(\S+)$", listed, re.M)}
    rows = [row.split(" ") for row in _git(repo, "for-each-ref", "--format=%(refname) %(objectname) %(symref)", "refs/remotes/origin").splitlines()]
    start = "refs/remotes/origin/"
    main = next((symref.removeprefix(start) for name, _, symref in rows if name == start + "HEAD"), "main")
    return main, {name.removeprefix(start): sha for name, sha, _ in rows if name != start + "HEAD"}


def _already_in(repo: Path, main: str, tip: str) -> bool:
    """Whether merging `tip` would leave `main` as it is, as after a squash merge.

    Components
    ----------
    - how: How is work that landed as a squash merge told apart?
    - how_parent: emc2p.entity_graph.open_branches.open_branches
    """
    merged = subprocess.run(["git", "-C", str(repo), "merge-tree", "--write-tree", main, tip], capture_output=True, text=True, check=False)
    return merged.returncode == 0 and merged.stdout.split("\n")[0] == _git(repo, "rev-parse", f"{main}^{{tree}}")


def open_branches(repo: Path, fetch: bool = True) -> dict[str, dict]:
    """Each open branch of `repo` by name: its commits, dates and the open branch it was started from.

    Components
    ----------
    - how: How is the age of unmerged work worked out?
    - how_parent: entity_graph.open_branches
    """
    default, tips = branch_tips(repo, fetch)
    if default not in tips:
        raise RuntimeError(f"{repo}: origin has no branch {default}")
    main = tips.pop(default)
    # A branch's own line of commits, newest first: what merges brought in is not on it.
    lines = {name: _git(repo, "rev-list", "--first-parent", tip, f"^{main}").split() for name, tip in tips.items()}
    lines = {name: line for name, line in lines.items() if line}  # the rest are merged
    names = {}
    for name in lines:
        names.setdefault(tips[name], []).append(name)
    found = {}
    for name, line in lines.items():
        # The nearest commit below the tip that is another branch's tip: this branch was started there.
        at = next((k for k, commit in enumerate(line) if k and commit in names), len(line))
        parent = min(names[line[at]]) if at < len(line) else None
        base = [f"^{main}"] + ([f"^{tips[parent]}"] if parent else [])
        rows = [row.split("\t", 2) for row in _git(repo, "log", "--format=%h\t%aI\t%s", tips[name], *base).splitlines()]
        found[name] = {
            "parent": parent, "tip": tips[name], "default": default,
            "opened": _git(repo, "log", "-1", "--format=%aI", line[at - 1]), "last": _git(repo, "log", "-1", "--format=%cI", tips[name]),
            "commits": rows, "behind": int(_git(repo, "rev-list", "--count", main, f"^{tips[name]}")),
            "landed": _already_in(repo, main, tips[name])}
    for name, branch in found.items():  # merged into another branch, but not into main
        holds = _git(repo, "for-each-ref", "--contains", branch["tip"], "--format=%(refname)", "refs/remotes/origin").splitlines()
        above = set()
        for other in (h.removeprefix("refs/remotes/origin/") for h in holds):
            if other in found and found[other]["tip"] != branch["tip"] and branch["tip"] not in lines[other]:
                above.add(other)
        branch["merged_into"] = sorted(above)
    return found


def _id(*parts: str) -> str:
    """A node id that lasts between builds and is safe in a link, whatever characters a branch's name has.

    Components
    ----------
    - how: How do links to a node survive a rebuild?
    - how_parent: emc2p.entity_graph.open_branches.branches_tree
    """
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()[:12]


def branches_tree(repos, fetch: bool = True) -> dict:
    """The open branches of the checkouts `repos` as a tree for `render_trees_html`.

    Raises RuntimeError when a repository can't be read, so none is left out unsaid.

    Components
    ----------
    - how: How does unmerged work become a page's data?
    - how_parent: entity_graph.open_branches
    """
    repos = [Path(r).resolve() for r in repos]
    with ThreadPoolExecutor() as pool:
        found = list(pool.map(lambda repo: open_branches(repo, fetch), repos))
    nodes = {"open_branches": {"name": "Open branches", "question": "Work that is not merged yet, the longest open first", "children": [], "components": {},
                               "child_nouns": ["repository", "repositories"]}}
    for repo, branches in zip(repos, found):
        origin = re.search(r"github\.com[:/](.+?)/(.+?)(?:\.git)?/?$", _git(repo, "remote", "get-url", "origin"))
        name, url = (origin[2], f"https://github.com/{origin[1]}/{origin[2]}") if origin else (repo.name, None)
        oldest = sorted(branches, key=lambda b: branches[b]["opened"])
        home = _id(name)
        nodes["open_branches"]["children"].append(home)
        nodes[home] = {
            "name": name, "components": {}, "source_url": url,
            "question": f"{len(branches)} open branch{'' if len(branches) == 1 else 'es'}" if branches else "Everything is merged",
            "ages": [{"text": "oldest {}", "since": branches[oldest[0]]["opened"]}] if branches else [],
            "children": [_id(name, b) for b in oldest]}
        for b in oldest:
            one, link = branches[b], b.replace("%", "%25").replace("#", "%23").replace("?", "%3F")
            facts = {"opened": one["opened"][:10], "last_commit": one["last"][:10], "commits": len(one["commits"]),
                     f"commits on {one['default']} since": one["behind"]}
            if one["parent"]:
                facts["started_from"] = one["parent"]
            if one["merged_into"]:
                facts["merged_into"] = ", ".join(one["merged_into"])
            if one["landed"]:
                facts["state"] = f"already in {one['default']}"
            commits = [{"value": subject, "date": day[:10], "commit": sha} for sha, day, subject in one["commits"][:MOST_COMMITS]]
            if len(one["commits"]) > MOST_COMMITS:
                commits.append({"value": f"and {len(one['commits']) - MOST_COMMITS} earlier commits"})
            nodes[_id(name, b)] = {
                "name": b, "question": one["commits"][0][2], "components": {"branch": [facts], "commit": commits},
                "ages": [{"text": "open {}", "since": one["opened"]}, {"text": "last commit {} ago", "since": one["last"]}],
                "source_url": url and f"{url}/tree/{link}", "diff_url": url and f"{url}/compare/{one['default']}...{link}",
                # Their place is below the repository, which is nearer the root, so the page shows these as links there.
                "children": [_id(name, k) for k in oldest if branches[k]["parent"] == b]}
    landed = [{"type": "branch", "when": {"state": f"already in {d}"}, "tone": "quiet", "label": f"Nothing left to merge: its changes are already in {d}",
               "badge": f"already in {d}"} for d in sorted({b["default"] for branches in found for b in branches.values()})]
    return {"root": "open_branches", "nodes": nodes, "child_noun": "branch", "child_nouns": "branches", "link_label": "Started from this branch", "rules": [],
            "styles": [{"type": "branch", "order": -10, "open": True, "labels": FACTS}, *landed]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("repos", type=Path, nargs="+", metavar="REPO_DIR")
    parser.add_argument("--no-fetch", action="store_true", help="use what the last fetch left in each checkout")
    args = parser.parse_args()
    tree = branches_tree(args.repos, not args.no_fetch)
    args.out.write_text(json.dumps(tree))
    print(f"wrote {args.out} ({len(tree['nodes']) - 1 - len(args.repos)} open branches in {len(args.repos)} repositories)")
