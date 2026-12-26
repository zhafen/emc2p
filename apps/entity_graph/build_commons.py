"""Build the Commons page and everything on its tabs, as listed in commons.yaml.

Usage: uv run python apps/entity_graph/build_commons.py OUT_DIR [--only TAB ...] [--reuse TAB ...] [--config FILE]

Writes OUT_DIR/index.html and the pages its tabs open (tower.html), to
publish together, and keeps each tree tab's JSON there. Tabs are built in
parallel. ``--reuse "How graph"`` takes a tab's file from the last build
in OUT_DIR instead of building it, and ``--only "Conversation topics"``
builds just that tab and reuses the rest. A tab that can't be built, or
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


def run(*command: str, cwd: Path = REPO) -> None:
    """Run `command`, raising RuntimeError with its output when it fails."""
    done = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"{shlex.join(command)}\n{done.stdout.strip()}")


def build_tab(tab: dict, out: Path) -> None:
    """Write `tab`'s file to `out` with its command, beside a temporary checkout of its ``at`` branch if it names one.

    The last build's file stays until the command has written a new one.

    Components
    ----------
    - how: How does one view get data that sits on another branch?
    """
    with tempfile.TemporaryDirectory() as tmp:
        cwd, new = REPO, Path(tmp) / out.name
        if "at" in tab:
            repo, branch = tab["at"].split()
            repo = (REPO / repo).resolve()
            cwd, checkout = Path(tmp), Path(tmp) / repo.name
            run("git", "-C", str(repo), "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
            run("git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(checkout), f"origin/{branch}")
        try:
            run(*(part.format(out=new, emc2p=REPO) for part in shlex.split(tab["build"])), cwd=cwd)
        finally:
            if "at" in tab:
                run("git", "-C", str(repo), "worktree", "remove", "--force", str(checkout))
        if not new.exists():
            raise RuntimeError(f"nothing written by {tab['build']}")
        shutil.move(new, out)


def read_tree(tab: dict, out: Path) -> dict:
    """The tree in `out`, with `tab`'s rules; an error if it holds nothing but its root."""
    tree = json.loads(out.read_text())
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
    files = {t["name"]: out_dir / (t.get("page") or t["name"].lower().replace(" ", "_") + ".json") for t in tabs}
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
                                 [(b["tab"], b["node"]) for b in config.get("bookmarks", [])])
    except ValueError as e:
        raise RuntimeError(str(e)) from None
    return page.replace("</title>", f'</title>\n<meta name="claude:search" content="{html.escape(config["search"])}">', 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--config", type=Path, default=HERE / "commons.yaml")
    parser.add_argument("--only", action="append", default=[], metavar="TAB")
    parser.add_argument("--reuse", action="append", default=[], metavar="TAB")
    args = parser.parse_args()
    config = yaml.safe_load(args.config.read_text())
    names = [t["name"] for t in config["tabs"]]
    unknown = [n for n in args.only + args.reuse if n not in names]
    if unknown:
        parser.error(f"no tab named {', '.join(unknown)}; the tabs are {', '.join(names)}")
    reuse = set(args.reuse) | ({n for n in names if n not in args.only} if args.only else set())
    try:
        page = build_commons(config, args.out_dir, reuse)
    except RuntimeError as e:
        raise SystemExit(f"The page was not built.\n\n{e}") from None
    (args.out_dir / "index.html").write_text(page)
    print(f"wrote {args.out_dir / 'index.html'} ({', '.join(names)}; reused: {', '.join(n for n in names if n in reuse) or 'none'})")
