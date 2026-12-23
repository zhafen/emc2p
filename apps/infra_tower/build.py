"""Build the infrastructure tower: every Python file of a repo as a column, stacked in floors by import depth.

Usage: uv run python apps/infra_tower/build.py OUT.html [REPO_DIR ...] [--back LABEL=HREF]

``--back`` adds a link back to the page this one is published beside (e.g.
``--back "Topics=index.html"`` when it rides along with the topics page).

Floors come from the registry's existing components, not new data: each
Python entity's ``imports`` rows, grouped by the file its ``entity_id``
row records (``filepath``), give a file-to-file import graph, completed by
the import statements of code no entity records; a file's
floor is the length of its longest chain of in-repo imports (files in an
import cycle share one floor). A column's silhouette is the file's own
text: one horizontal slice per run of lines, as wide as those lines.

Components
----------
- how: How is the layering of a codebase seen at a glance?
- how_parent: emc2p_visualization
- source_file: apps/infra_tower/tower.html
"""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "entity_graph"))
from build_how_tree import expand  # noqa: E402

from emc2p.entity_graph.source_links import _python_line  # noqa: E402
from emc2p.registrar import Registrar  # noqa: E402

SLICES = 48  # silhouette resolution: max slices per column


def module(rel: str) -> str:
    """Dotted module name of a repo-relative Python path."""
    return rel[:-3].replace("/", ".").removesuffix(".__init__")


def file_imports(repos: list[Path]) -> tuple[dict[str, set[str]], dict[str, Path], set[str], list[list]]:
    """Map each tracked Python file of `repos` to the files it imports among them, from ``imports`` components.

    Files are keyed ``<repo name>/<path>``. A dotted import resolves first within the
    importing file's own repo (package path or bare stem, for sys.path-style imports), then
    to another repo's package, so a downstream repo's imports of emc2p land on emc2p's
    files. A package under ``src/`` is imported without that prefix. The registry only holds
    imports of documented code, so ``written_imports`` supplies the rest. Also returns each
    file's path on disk, the files the registry holds any entity for, and the line-level links
    from ``link_lines``.

    Components
    ----------
    - how: How are links between modules recovered from stored entities?
    - how_parent: apps.infra_tower.build
    """
    disk, local, shared, imps, calls, known = {}, {}, {}, [], [], set()
    for repo in repos:
        rels = subprocess.run(["git", "-C", str(repo), "ls-files", "*.py"], capture_output=True, text=True,
                              check=True).stdout.split()
        inner = {r: r.removeprefix("src/") for r in rels}  # path as imported: src/ itself is never part of it
        packages = {i.split("/")[0] for i in inner.values() if i.count("/") == 1 and i.endswith("/__init__.py")}
        names = local[repo.name] = {}
        for r in rels:
            q = f"{repo.name}/{r}"
            disk[q] = repo / r
            names[module(r)] = names[module(inner[r])] = q
            names.setdefault(Path(r).stem, q)
            if inner[r].split("/")[0] in packages:
                shared[module(inner[r])] = q
        dirs = sorted({r.split("/")[0] for r in rels if "/" in r})
        here = os.getcwd(); os.chdir(repo)  # load with repo-relative paths, so entity paths and modules match
        try:
            reg = Registrar.from_manifest(expand([f"py:{d}" for d in dirs])).registry
        finally:
            os.chdir(here)
        ids = reg.get("entity_id").to_pandas()[["value", "path", "filepath"]].rename(columns={"value": "entity_id"})
        ids["rel"] = ids["filepath"]
        ids["filepath"] = repo.name + "/" + ids["filepath"].astype(str)
        known |= set(ids["filepath"])
        imps.append(reg.get("imports").to_pandas().merge(ids, on="entity_id"))
        calls.append(reg.get("calls").to_pandas().merge(ids, on="entity_id"))
    imp, calls = pd.concat(imps), pd.concat(calls)

    def find(src, dotted):  # module name -> file, own repo first
        return local[src.split("/")[0]].get(dotted) or shared.get(dotted)

    deps = {f: set() for f in disk}
    written = [(f, t) for f in disk for t in written_imports(disk[f], module(f.split("/", 1)[1].removeprefix("src/")))]
    for src, target in [*zip(imp["filepath"], imp["value"]), *written]:
        if src not in deps:
            continue
        parts = target.split(".")
        for k in range(len(parts), 0, -1):  # longest module prefix wins
            hit = find(src, ".".join(parts[:k]))
            if hit:
                if hit != src:
                    deps[src].add(hit)
                break
    return deps, disk, known, link_lines(disk, imp, calls, find, deps)


def written_imports(path: Path, name: str) -> list[str]:
    """Dotted targets of every import statement in the file at `path`, whose module is `name`.

    Relative imports are made absolute, and imports inside functions count.

    Components
    ----------
    - how: How are links found for code that no stored entity describes?
    - how_parent: apps.infra_tower.build.file_imports
    """
    package = name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
    out = []
    for node in ast.walk(ast.parse(path.read_text(errors="replace"))):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            base = ".".join([*base, *([node.module] if node.module else [])])
            out += [f"{base}.{a.name}" if base else a.name for a in node.names]
    return out


def link_lines(disk: dict[str, Path], imp, calls, find, deps: dict[str, set[str]]) -> list[list]:
    """Line-level import links ``[called_file, called_line, calling_file, calling_line]``.

    A call recorded in ``calls`` whose first name was imported (by the calling entity or its
    module) links the called definition's line to the calling entity's line; an imported
    file with no such call links to the import statement instead.

    Components
    ----------
    - how: How is an import tied to where the imported name is defined and used?
    - how_parent: apps.infra_tower.build
    """
    trees, out, seen = {}, set(), set()

    def tree(f):
        if f not in trees:
            trees[f] = ast.parse(disk[f].read_text(errors="replace"))
        return trees[f]

    def mod(f):
        return module(f.split("/", 1)[1])

    def resolve(src, target):  # dotted name -> (file, line of the deepest definition found there)
        parts = target.split(".")
        for k in range(len(parts), 0, -1):
            hit = find(src, ".".join(parts[:k]))
            if hit:
                rest = parts[k:]
                for j in range(len(rest), 0, -1):
                    line = _python_line(tree(hit), rest[:j])
                    if line:
                        return hit, line
                return hit, 1
        return None, None

    def entity_line(f, path):
        qual = path.split(":", 1)[-1].split(".")
        m = mod(f).split(".")
        rest = qual[len(m):] if qual[:len(m)] == m else qual[1:]
        return (_python_line(tree(f), rest) if rest else None) or 1

    def use_line(f, call):  # first line of a module-level call
        text = disk[f].read_text(errors="replace").splitlines()
        return next((i + 1 for i, t in enumerate(text) if call + "(" in t), 1)

    imported = {}  # (file, entity path) -> {local name: dotted target}
    for f, path, target in zip(imp["filepath"], imp["path"], imp["value"]):
        imported.setdefault((f, path), {})[target.split(".")[-1]] = target
    for f, rel, path, call in zip(calls["filepath"], calls["rel"], calls["path"], calls["value"]):
        if f not in deps:
            continue
        head, *tail = call.split(".")
        top = f"{rel}:{mod(f)}"
        target = imported.get((f, path), {}).get(head) or imported.get((f, top), {}).get(head)
        if not target:
            continue
        hit, line = resolve(f, ".".join([target, *tail]))
        if hit and hit != f and hit in deps[f]:
            at = entity_line(f, path) if path != top else use_line(f, call)
            out.add((hit, line, f, at)); seen.add((hit, f))
    for f in deps:  # imports never called from a recorded function: link to the import statement
        missing = {h for h in deps[f] if (h, f) not in seen}
        if not missing:
            continue
        for node in ast.walk(tree(f)):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                base = node.module if isinstance(node, ast.ImportFrom) else None
                for a in node.names:
                    hit, line = resolve(f, f"{base}.{a.name}" if base else a.name)
                    if hit in missing:
                        out.add((hit, line, f, node.lineno))
    return [list(x) for x in sorted(out)]


def floors(deps: dict[str, set[str]]) -> dict[str, int]:
    """Assign each file the length of its longest in-repo import chain, cycles collapsed (Tarjan SCC).

    Components
    ----------
    - how: How is a tower level chosen for each source file from the import graph?
    - how_parent: apps.infra_tower.build
    """
    index, low, stack, on, comp, n = {}, {}, [], set(), {}, [0]

    def visit(v):
        index[v] = low[v] = n[0]; n[0] += 1; stack.append(v); on.add(v)
        for w in deps[v]:
            if w not in index:
                visit(w); low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            while True:
                w = stack.pop(); on.discard(w); comp[w] = v
                if w == v:
                    break

    sys.setrecursionlimit(10000)
    for v in deps:
        if v not in index:
            visit(v)
    memo = {}

    def depth(c):
        if c not in memo:
            memo[c] = 0
            members = [f for f in deps if comp[f] == c]
            ups = {comp[w] for f in members for w in deps[f]} - {c}
            memo[c] = 1 + max((depth(u) for u in ups), default=-1)
        return memo[c]

    return {f: depth(comp[f]) for f in deps}


def silhouette(path: Path) -> tuple[int, list[int]]:
    """Line count and per-slice widths (longest line in each run of lines) of a text file.

    Components
    ----------
    - how: How does a column take the outline of a file's text?
    - how_parent: apps.infra_tower.build
    """
    lines = path.read_text(errors="replace").expandtabs(4).splitlines() or [""]
    per = max(1, -(-len(lines) // SLICES))
    return len(lines), [max(len(l.rstrip()) for l in lines[i:i + per]) for i in range(0, len(lines), per)]


if __name__ == "__main__":
    args, back = sys.argv[1:], None
    if "--back" in args:
        i = args.index("--back"); label, href = args[i + 1].split("=", 1); back = {"label": label, "href": href}
        del args[i:i + 2]
    out = Path(args[0])
    repos = [Path(r).resolve() for r in args[1:]] or [HERE.parents[1]]
    deps, disk, known, links = file_imports(repos)
    # Each repository is its own tower: floors from its own imports only, and the towers stacked by
    # repository-level imports (a repository sits one level above the highest repository it imports).
    repo = lambda f: f.split("/")[0]
    fl = floors({f: {d for d in ds if repo(d) == repo(f)} for f, ds in deps.items()})
    levels = floors({r.name: {repo(d) for f, ds in deps.items() if repo(f) == r.name for d in ds} - {r.name}
                     for r in repos})
    rows = []
    for f in disk:
        n, shape = silhouette(disk[f])
        rows.append(dict(f=f, floor=fl[f], lines=n, shape=shape, deps=sorted(deps[f]),
                         users=sorted(g for g in deps if f in deps[g]), known=f in known))
    head = lambda r: subprocess.run(["git", "-C", str(r), "rev-parse", "--short", "HEAD"],
                                    capture_output=True, text=True).stdout.strip()
    data = dict(repo=" + ".join(r.name for r in repos), commit=", ".join(f"{r.name} {head(r)}" for r in repos),
                files=rows, links=links, levels=levels, back=back)
    template = (HERE / "tower.html").read_text()
    out.write_text(template.replace("/*DATA*/", json.dumps(data, separators=(",", ":"))))
    by = {}
    for r in rows:
        by.setdefault(r["floor"], []).append(r)
    for k in sorted(by):
        print(f"floor {k}: {len(by[k])} files, {sum(r['lines'] for r in by[k])} lines, max {max(r['lines'] for r in by[k])}")
