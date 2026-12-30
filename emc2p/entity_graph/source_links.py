"""Links from each node of a drill-down tree to the file and line behind it on GitHub.

A node's link is pinned to the commit its repository's checkout is at,
so line numbers match the code the tree was built from (an older
checkout, e.g. a scratch worktree for a change view, links to its own
older commit).

Components
----------
- how: How does a reader jump from a node to the code or file behind the node?
- how_parent: render_tree_html
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import os
import re
import subprocess
from functools import cache
from pathlib import Path

from . import _clean, _py_module, _repo_root

_GITHUB_FILE = re.compile(r"https://github\.com/[^/]+/([^/]+)/blob/[^/]+/([^#?]+)")
_PACKAGE_PREFIX = re.compile(r"^(\w[\w.-]*):(?!:)(.+)$")  # "emc2p:emc2p/x.py::Name"
IMAGE_TYPES = {".svg": "svg+xml", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp"}
_PARSED: dict = {}  # (path, mtime) -> (lines, ast or None)


@cache
def _repo_info(root: str) -> dict | None:
    """``{"url", "commit"}`` of the git checkout at `root`: its origin as ``https://github.com/OWNER/REPO`` and its HEAD."""
    def git(*args):
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=False)
        return r.stdout.strip() if r.returncode == 0 else ""

    remote, commit = git("remote", "get-url", "origin"), git("rev-parse", "HEAD")
    m = re.search(r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", remote.replace(":", "/"))
    if not (m and commit):
        return None
    return {"url": f"https://github.com/{m[1]}/{m[2]}", "commit": commit}


def source_url(path: str | Path, line: int | None = None, repos: dict | None = None) -> str | None:
    """GitHub URL of `path` (a file or directory) in the repository holding it, at that checkout's commit.

    Files get ``/blob/<commit>/<path>`` plus ``#L<line>`` when `line` is
    given; directories get ``/tree/<commit>/<path>``. `repos` maps a
    repository root to ``{"url": "https://github.com/OWNER/REPO",
    "commit": SHA}``; a root missing from it is read from git (its
    ``origin`` remote and ``HEAD``). None when `path` doesn't exist or no
    repository is found.

    Components
    ----------
    - how: How is a file and line turned into a web address pinned to one commit?
    """
    path = os.path.abspath(path)
    if not os.path.exists(path):
        return None
    is_dir = os.path.isdir(path)
    root = _repo_root(os.path.join(path, "_") if is_dir else path)
    if root is None:
        return None
    info = (repos or {}).get(root) or (repos or {}).get(Path(root)) or _repo_info(root)
    if not info:
        return None
    rel = Path(os.path.relpath(path, root)).as_posix()
    url = f"{info['url'].rstrip('/')}/{'tree' if is_dir else 'blob'}/{info['commit']}/{'' if rel == '.' else rel}"
    return url + (f"#L{line}" if line and not is_dir else "")


def definition_line(path: str | Path, name: str) -> int | None:
    """1-based line where `name` is defined in the file at `path`, or None.

    `name` is a dotted path. In a Python file it is a qualified name
    (``Class.method``, a module-level ``VARIABLE``), found through the
    syntax tree; in a YAML file, a chain of nested mapping keys
    (``topic.subtopic``). Otherwise, or when that lookup fails, the
    first line mentioning `name` as a whole word.

    Components
    ----------
    - how: How is the place a name is defined found inside a file?
    """
    path = str(path)
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return None
    if key not in _PARSED:
        text = Path(path).read_text(errors="replace")
        tree = None
        if path.endswith(".py"):
            try:
                tree = ast.parse(text)
            except SyntaxError:
                pass
        _PARSED[key] = (text.splitlines(), tree)
    lines, tree = _PARSED[key]
    parts = name.split(".")
    line = _python_line(tree, parts) if tree is not None else None
    if line is None and path.endswith((".yaml", ".yml")):
        line, indent = 0, -1
        for part in parts:
            pat, child, found = re.compile(rf"""^\s*['"]?{re.escape(part)}['"]?\s*:(\s|$)"""), None, None
            for i in range(line, len(lines)):
                stripped = lines[i].strip()
                if not stripped or stripped.startswith("#"):
                    continue
                cur = len(lines[i]) - len(lines[i].lstrip())
                if cur <= indent:
                    break
                child = cur if child is None else child
                if cur == child and pat.match(lines[i]):
                    found = i
                    break
            if found is None:
                line = None
                break
            line, indent = found + 1, child
    if line:
        return line
    word = re.compile(rf"(?<![\w.]){re.escape(name)}(?!\w)")
    return next((i + 1 for i, text in enumerate(lines) if word.search(text)), None)


def _python_line(tree: ast.Module, parts: list[str]) -> int | None:
    """Line of the definition reached by following `parts` (``["Class", "method"]``) down a Python syntax tree.

    Looks through ``if``/``try``/``with`` blocks of each scope; a name is a
    class or function's own name or a plain assignment target.
    """
    def scope(body):
        for s in body:
            yield s
            if isinstance(s, (ast.If, ast.Try, ast.With, ast.AsyncWith)):
                for block in ("body", "orelse", "finalbody"):
                    yield from scope(getattr(s, block, []))
                for h in getattr(s, "handlers", []):
                    yield from scope(h.body)

    def names(s):
        if isinstance(s, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            return {s.name}
        targets = s.targets if isinstance(s, ast.Assign) else [s.target] if isinstance(s, ast.AnnAssign) else []
        return {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}

    node, body = None, tree.body
    for part in parts:
        node = next((s for s in scope(body) if part in names(s)), None)
        if node is None:
            return None
        body = getattr(node, "body", [])
    return node.lineno if node is not None else None


def add_source_urls(registry, tree: dict, repos: dict | None = None) -> dict:
    """Give each node of `tree` (built from `registry`) a ``source_url`` to the file and line behind it.

    A Python entity links to its definition (a module to its file); an
    entity with a ``source_file`` links to that path (relative to the
    repository holding the entity's own definition; a ``pkg:path`` prefix
    names a sibling checkout, or else an installed package, to resolve
    it in), at the named definition when one follows ``::``; a
    ``source_file`` that is a web address is the link itself, and one to a
    file on GitHub shortens the node's ``location`` to ``repository:path``; any other
    entity links to the line of its key in the YAML file defining it.
    Builtins resolve to their builtins directory, in the checkout this
    build reads when one is named like the project holding them. Nodes
    with no file found get none. `repos` is as for `source_url`. Returns `tree`.

    Components
    ----------
    - how: How does every node of a drill-down tree learn where to send a reader for the real thing?
    """
    from ..dataflows.etl.load_manifest import _BUILTINS_DIRS

    files, keys = {}, {}
    for r in registry.get("entity_id").to_pandas().itertuples():
        path = str(r.path)
        keys[r.value] = path.split(":", 1)[1] if ":" in path else path
        files[r.value] = _clean(r.filepath) or ""
    # Builtins ("tag.stem") live in a registered directory; read it from the
    # checkout this build's own files come from when one is named like it
    # (e.g. an older worktree), else from where it was registered.
    roots = {_repo_root(os.path.abspath(f)) for f in set(files.values()) if f and os.path.exists(f)} - {None}
    builtin_dirs = {}
    for tag, d in _BUILTINS_DIRS:
        d, home = str(d), _repo_root(os.path.join(str(d), "_"))
        same = [os.path.join(r, os.path.relpath(d, home)) for r in roots
                if home and os.path.basename(r) == os.path.basename(home)]
        builtin_dirs[tag] = next((c for c in same if os.path.isdir(c)), d)
    for i, f in files.items():
        tag, _, stem = f.partition(".")
        if f and not os.path.exists(f) and tag in builtin_dirs:
            files[i] = next((str(p) for p in (Path(builtin_dirs[tag]) / f"{stem}{e}" for e in (".yaml", ".yml"))
                             if p.exists()), f)
    stand_in = {}
    if "source_file" in registry.component_types:
        for row in registry.get("source_file").to_pandas().to_dict("records"):
            if _clean(row.get("value")):
                stand_in.setdefault(row["entity_id"], str(row["value"]))

    def package_root(package, own_root):
        # A sibling checkout of own_root named after the package, else the installed package's checkout.
        for d in {package, package.replace("_", "-"), package.replace("-", "_")}:
            d = os.path.join(os.path.dirname(own_root), d)
            if os.path.exists(os.path.join(d, ".git")):
                return d
        try:
            spec = importlib.util.find_spec(package)
        except (ImportError, ValueError):
            spec = None
        return _repo_root(spec.origin) if spec and spec.origin else None

    for i, n in tree["nodes"].items():
        f = files.get(i)
        if not f:
            continue
        path, name = f, keys[i]
        if i in stand_in:
            loc = stand_in[i]
            if loc.startswith("https://"):
                n["source_url"] = loc
                if m := _GITHUB_FILE.match(loc):
                    n["location"] = f"{m[1]}:{m[2]}"
                continue
            m = _PACKAGE_PREFIX.match(loc)
            base = _repo_root(os.path.abspath(f)) or os.path.dirname(os.path.abspath(f))
            if m:
                loc = m[2]
                base = package_root(m[1], base)
            rel, _, name = loc.partition("::")
            path = os.path.join(base, rel) if base else None
        elif f.endswith(".py"):
            name = name[len(_py_module(name, f)) + 1:]
        line = definition_line(path, name) if path and name and os.path.isfile(path) else None
        url = source_url(path, line, repos) if path else None
        if url:
            n["source_url"] = url
    return tree


def add_images(registry, tree: dict) -> dict:
    """Give each ``image`` row of `tree` (built from `registry`) its file's content, as a data URI under ``_src``.

    The viewer shows it in an ``<img>``, where an SVG can't run scripts or
    fetch anything. A row gets none, and shows as plain fields, when its
    file is missing, isn't one of `IMAGE_TYPES`, or lies outside the
    repository defining the entity. Returns `tree`.

    Components
    ----------
    - how: How does a page hosted alone still show pictures kept as files?
    - how_parent: render_tree_html
    """
    files = {r.value: _clean(r.filepath) for r in registry.get("entity_id").to_pandas().itertuples()}
    for i, n in tree["nodes"].items():
        for row in (n.get("components") or {}).get("image", []):
            root = files.get(i) and _repo_root(os.path.abspath(files[i]))
            path = root and (Path(root) / str(row.get("value"))).resolve()
            if path and path.is_relative_to(Path(root).resolve()) and path.is_file() and path.suffix.lower() in IMAGE_TYPES:
                data = base64.b64encode(path.read_bytes()).decode()
                row["_src"] = f"data:image/{IMAGE_TYPES[path.suffix.lower()]};base64,{data}"
    return tree
