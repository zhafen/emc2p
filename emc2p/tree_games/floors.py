"""Read a file as a building: the floors, the rooms on each floor, and the streets to other buildings.

A floor is a top-level function or class, in the file's order, and the rooms of a class are its methods.
Files without functions get floors from what they have at the top level: the keys of YAML, TOML and JSON,
the blocks of Terraform, the headings of Markdown, the section comments of CSS. Any other file has no
floors, and stands as a plain single-storey building. A street joins two files when one imports the other.
Standard library only, so YAML keys are read from the text.

Components
----------
- how: How is the inside of a file laid out as a building?
- how_parent: emc2p_tree_city_builder
"""

from __future__ import annotations

import ast
import json
import posixpath
import re

MOST_FLOORS, MOST_ROOMS = 40, 24  # of one building, one floor; what is over is counted, not listed
FLOOR_TEXT = 140  # longest description of a floor, in characters
_SCRIPT = re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:(function)\b\s*\*?\s*|(?:abstract\s+)?(class)\s+)([\w$]+)"
                     r"|^(?:export\s+)?(?:const|let|var)\s+([\w$]+)[^=\n]*=\s*(?:async\s*)?(?:function\b|\([^)\n]*(?:\)[^=\n]*=>|$)|[\w$]+\s*=>)")
_STARTS = {  # what starts a floor in a file without functions, by ending; the first group is the name
    "yaml": r"^(?!---|#)[\"']?([^\s\"'#\[{\-][^\"'#:]*)[\"']?:(?:\s|$)", "toml": r"^\[+\s*([^\]]+?)\s*\]",
    "tf": r"^([a-z]\w*(?:\s+\"[^\"]+\")*)\s*\{", "md": r"^#{1,2}\s+(.+?)\s*#*$", "css": r"^/\*[\s*=-]*([^*\n]*\w[^*\n]*?)[\s=-]*\*/",
}
_KINDS = {"yaml": "key", "toml": "section", "json": "key", "tf": "block", "md": "heading", "css": "section"}
_SAME = {"yml": "yaml", "markdown": "md", "hcl": "tf", "tfvars": "tf"}
SCRIPTS = ("ts", "tsx", "js", "jsx", "mjs")


def _ending(rel: str) -> str:
    ending = rel.rpartition("/")[2].rpartition(".")[2].lower()
    return _SAME.get(ending, ending)


def _short(text: str | None) -> str:
    text = " ".join((text or "").replace("``", "").strip().split("\n\n")[0].split())
    return text if len(text) <= FLOOR_TEXT else text[:FLOOR_TEXT].rsplit(" ", 1)[0] + " …"


def _python(text: str) -> list[dict]:
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    out = []
    for node in ast.parse(text).body:
        if isinstance(node, defs):
            is_class = isinstance(node, ast.ClassDef)
            rooms = [child.name for child in node.body if isinstance(child, defs)] if is_class else []
            out.append(dict(n=node.name, k="class" if is_class else "function", l=node.end_lineno - node.lineno + 1,
                            d=_short(ast.get_docstring(node)), r=list(dict.fromkeys(rooms))))
    return out


def _started(text: str, kind: str, pattern: re.Pattern) -> list[dict]:
    """Floors that each reach from a line that matches to the next such line."""
    lines, starts, fence, note = text.splitlines(), [], False, ""
    for i, line in enumerate(lines):
        if kind == "heading" and line.startswith(("```", "~~~")):
            fence = not fence
        found = None if fence else pattern.match(line)
        if found:
            starts.append((i, next(g for g in reversed(found.groups()) if g), "class" if kind == "function" and found[2] else kind))
    out = []
    for (i, name, what), (end, *_) in zip(starts, [*starts[1:], (len(lines),)]):
        if kind == "heading":  # the first words under a heading say more than the heading does
            note = next((line for line in lines[i + 1:end] if line.strip() and not line.startswith(("#", "```", "|", "<"))), "")
        elif kind == "function":  # the comment that ends just above
            above = lines[i - 1].strip() if i else ""
            note = above.strip("/* ") if above.startswith("//") or above.endswith("*/") else ""
        out.append(dict(n=" ".join(name.replace('"', "").split()), k=what, l=end - i, d=_short(note), r=[]))
    return out


def floors(rel: str, text: str) -> list[dict]:
    """The floors of a file, top to bottom: ``n`` name, ``k`` kind, ``l`` lines, ``d`` the start of the
    description and ``r`` the names of the rooms. A name that occurs again gets a number, so that each
    floor of a building has its own. An empty list for a file with nothing to tell floors by.

    Components
    ----------
    - how: How is the top level of one file read?
    - how_parent: tree_games.floors
    """
    ending = _ending(rel)
    try:
        if ending == "py":
            found = _python(text)
        elif ending in SCRIPTS:
            found = _started(text, "function", _SCRIPT)
        elif ending == "json":
            data = json.loads(text)
            found = [dict(n=key, k="key", l=0, d="", r=[]) for key in data] if isinstance(data, dict) else []
        elif ending in _STARTS:
            found = _started(text, _KINDS[ending], re.compile(_STARTS[ending]))
        else:
            found = []
    except (SyntaxError, ValueError, RecursionError):  # a file that doesn't parse stands without floors
        return []
    seen: dict[str, int] = {}
    for floor in found:
        floor["n"] = _short(floor["n"])
        seen[floor["n"]] = again = seen.get(floor["n"], 0) + 1
        if again > 1:
            floor["n"] += f" ({again})"
    return found


def cut(found: list[dict]) -> tuple[list[dict], int]:
    """At most MOST_FLOORS floors with at most MOST_ROOMS rooms each, empty fields left out, and how
    many floors were left out. A class keeps the number of rooms left out as ``m``.

    Components
    ----------
    - how: How is a very tall building kept small enough for the page?
    - how_parent: tree_games.floors
    """
    out = []
    for floor in found[:MOST_FLOORS]:
        kept = {k: v for k, v in floor.items() if v}
        if len(floor["r"]) > MOST_ROOMS:
            kept.update(r=floor["r"][:MOST_ROOMS], m=len(floor["r"]) - MOST_ROOMS)
        out.append(kept)
    return out, max(0, len(found) - MOST_FLOORS)


def imports(texts: dict[str, str]) -> dict[str, list[str]]:
    """Which files each file of a repository imports, from the text of each by relative path. Only
    files among ``texts`` count, a file never imports itself, and Python and script files are read.

    Components
    ----------
    - how: How are the files that use each other joined by streets?
    - how_parent: tree_games.floors
    """
    modules: dict[str, str] = {}
    for rel in texts:
        if rel.endswith(".py"):
            parts = rel[:-3].removesuffix("/__init__").split("/")
            for start in range(2 if parts[0] == "src" else 1):  # a package under src is imported without it
                modules[".".join(parts[start:])] = rel
    out = {}
    for rel, text in texts.items():
        found: list[str | None] = []
        if rel.endswith(".py"):
            try:
                nodes = list(ast.walk(ast.parse(text)))
            except (SyntaxError, ValueError, RecursionError):
                continue
            here = rel.split("/")[:-1]
            for node in nodes:
                if isinstance(node, ast.Import):
                    found += [modules.get(alias.name) for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    above = here[:len(here) - node.level + 1] if node.level else []
                    base = ".".join([*above, *(node.module or "").split(".")]).strip(".")
                    for alias in node.names:  # a name may be a module of the package, else it is something in the package
                        found.append(modules.get(f"{base}.{alias.name}") or modules.get(base))
        elif _ending(rel) in SCRIPTS:
            for path in re.findall(r"""(?:from|import)\s*\(?\s*["'](\.[^"']*)["']""", text):
                near = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
                stem = re.sub(r"\.(js|jsx|mjs)$", "", near)
                tries = [near, *(f"{stem}{mid}.{end}" for mid in ("", "/index") for end in SCRIPTS)]
                found.append(next((t for t in tries if t in texts), None))
        out[rel] = sorted({f for f in found if f and f != rel})
    return {rel: to for rel, to in out.items() if to}
