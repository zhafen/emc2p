"""Build the Commons page and everything on its tabs, as listed in commons.yaml.

Usage: uv run python apps/entity_graph/build_commons.py OUT_DIR [--only TAB ...] [--reuse TAB ...] [--branch NAME] [--config FILE]

Writes OUT_DIR/index.html and the pages its tabs open (tower.html), to
publish together, and keeps each tree tab's JSON there. Tabs are built in
parallel. ``--reuse "World registry"`` takes a tab's file from the last build
in OUT_DIR instead of building it, and ``--only "Conversation topics"``
builds just that tab and reuses the rest. ``diffs`` there stands for every
branch diff, whose tabs are named after their branches. ``--branch`` names
the working branch when no branch is checked out. A tab that can't be built, or
reused, stops the build with its error; none is ever left out.

Components
----------
- how: How do separately built hierarchies end up behind one switch, with none forgotten?
- how_parent: emc2p_multi_view_pages
- source_file: apps/entity_graph/commons.yaml
"""
import argparse
import html
import json
import re
import shlex
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from emc2p.entity_graph import render_trees_html

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent


def run(*command: str) -> None:
    """Run `command` from the emc2p checkout, raising RuntimeError with its output when it fails."""
    done = subprocess.run(command, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"{shlex.join(command)}\n{done.stdout.strip()}")


def name_diffs(config: dict, branch: str | None = None) -> dict:
    """`config` with each ``diff`` tab named after its branch and given the command that builds it.

    ``diff: .`` is the branch checked out here (`branch`, when given): what
    it and the uncommitted work changed since origin/main. Any other is a
    branch on origin, compared with where it left the working branch or,
    with ``since: main``, with where it left main. It is left out when
    ``diff: .`` already shows it, so no branch has two tabs. Raises
    RuntimeError when ``diff: .`` is listed but no branch is checked out
    and none is given. A tab's ``repo`` goes before the branch in its name.

    Components
    ----------
    - how: How does one kind of tab show what any branch changed?
    """
    tabs, script = [], "bash ../story-simulator/scripts/build_how_graph.sh"
    if not any(t.get("diff") == "." for t in config["tabs"]):
        branch = None  # no tab shows the working branch
    elif not branch:
        branch = subprocess.run(["git", "-C", str(REPO), "branch", "--show-current"], capture_output=True, text=True, check=True).stdout.strip()
        if not branch:
            raise RuntimeError(f"no branch is checked out in {REPO}: name the working branch with --branch")
    for tab in config["tabs"]:
        if tab.get("diff") == ".":
            tab = {**tab, "name": branch, "build": f"{script} --changes {{out}}"}
        elif "diff" in tab:
            if tab["diff"] == branch:
                continue
            tab = {**tab, "name": tab["diff"], "build": f"{script} --branch {shlex.quote(tab['diff'])} {{out}} {tab.get('since', '')}".rstrip()}
        if "diff" in tab and "repo" in tab:
            tab["name"] = f"{tab['repo']}: {tab['name']}"
        tabs.append(tab)
    return {**config, "tabs": tabs}


def build_tab(tab: dict, out: Path) -> None:
    """Write `tab`'s file to `out` with its command. The last build's file stays until the command has written a new one."""
    with tempfile.TemporaryDirectory() as tmp:
        new = Path(tmp) / out.name
        run(*(part.format(out=new) for part in shlex.split(tab["build"])))
        if not new.exists():
            raise RuntimeError(f"nothing written by {tab['build']}")
        shutil.move(new, out)


def read_tree(tab: dict, out: Path) -> dict:
    """The tree in `out`, from `tab`'s ``root`` node down when it names one, with `tab`'s rules; an error if it holds nothing but its root.

    When the tab names its ``repo``, only that repository's own component types count as definitions there.
    """
    tree = json.loads(out.read_text())
    if "repo" in tab:
        for n in tree["nodes"].values():
            if f"/{tab['repo']}/blob/" not in (n.get("source_url") or ""):
                n.pop("defines", None)
    if "root" in tab:
        nodes, keep = tree["nodes"], {}
        todo = [k for k, n in nodes.items() if n["name"] == tab["root"]]
        if len(todo) != 1:
            raise RuntimeError(f"{out} has {len(todo)} nodes named {tab['root']}")
        tree["root"] = todo[0]
        while todo:
            key = todo.pop()
            if key not in keep:
                keep[key] = nodes[key]
                todo += nodes[key]["children"]
        tree["nodes"] = {k: n for k, n in nodes.items() if k in keep}
    if len(tree["nodes"]) < 2:
        raise RuntimeError(f"{out} has no nodes below its root")
    return {**tree, "rules": tab["rules"]} if "rules" in tab else tree


def build_commons(config: dict, out_dir: Path, reuse=()) -> str:
    """Build every tab of `config` into `out_dir`, except the names in `reuse`, and return the page.

    Raises RuntimeError naming every tab that failed, or a bookmark whose node isn't there.

    Components
    ----------
    - how: How does one list decide which tabs the page has?
    """
    tabs, trees, failed = config["tabs"], {}, []
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {t["name"]: out_dir / (t.get("page") or re.sub(r"\W+", "_", t["name"].lower()) + ".json") for t in tabs}
    with ThreadPoolExecutor() as pool:
        jobs = {t["name"]: pool.submit(build_tab, t, files[t["name"]]) for t in tabs if t["name"] not in reuse}
    for tab in tabs:
        name = tab["name"]
        try:
            if name in jobs:
                jobs[name].result()
            if not files[name].exists():
                raise RuntimeError(f"no {files[name]} to reuse")
            if "page" not in tab:
                trees[name] = read_tree(tab, files[name])
        except (RuntimeError, ValueError, KeyError) as e:
            failed.append(f"{name}: {type(e).__name__}: {e}")
    if failed:
        raise RuntimeError("\n\n".join(failed))
    try:
        page = render_trees_html(list(trees.items()), config["title"], [(t["name"], t["page"]) for t in tabs if "page" in t],
                                 [(b["tab"], b["node"]) for b in config.get("bookmarks", [])],
                                 {t["name"]: t["key"] for t in tabs if "key" in t})
    except ValueError as e:
        raise RuntimeError(str(e)) from None
    return page.replace("</title>", f'</title>\n<meta name="claude:search" content="{html.escape(config["search"])}">', 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--config", type=Path, default=HERE / "commons.yaml")
    parser.add_argument("--only", action="append", default=[], metavar="TAB")
    parser.add_argument("--reuse", action="append", default=[], metavar="TAB")
    parser.add_argument("--branch", help="the working branch's name, when the checkout is detached")
    args = parser.parse_args()
    try:
        config = name_diffs(yaml.safe_load(args.config.read_text()), args.branch)
    except RuntimeError as e:
        raise SystemExit(str(e)) from None
    diffs = [t["name"] for t in config["tabs"] if "diff" in t]
    args.only, args.reuse = ([n for a in given for n in (diffs if a == "diffs" else [a])] for given in (args.only, args.reuse))
    names = [t["name"] for t in config["tabs"]]
    unknown = [n for n in args.only + args.reuse if n not in names]
    if unknown:
        parser.error(f"no tab named {', '.join(unknown)}; the tabs are {', '.join(names)}, and diffs for every branch diff")
    reuse = set(args.reuse) | ({n for n in names if n not in args.only} if args.only else set())
    try:
        page = build_commons(config, args.out_dir, reuse)
    except RuntimeError as e:
        raise SystemExit(f"The page was not built.\n\n{e}") from None
    (args.out_dir / "index.html").write_text(page)
    print(f"wrote {args.out_dir / 'index.html'} ({', '.join(names)}; reused: {', '.join(n for n in names if n in reuse) or 'none'})")
