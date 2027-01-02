"""Hamilton DAG for loading entity-first data from Python source files.

Components
----------
- how: How do Python modules, classes and functions become entities?
- how_parent: emc2p_ingestion
"""

import ast
import re
import textwrap
from pathlib import Path

import yaml

from ...config import DOCSTRING_COMPONENTS_PATTERN

_COMPONENTS_HEADER_RE = re.compile(DOCSTRING_COMPONENTS_PATTERN, re.MULTILINE)
_SECTION_HEADER_RE = re.compile(r"^[ \t]*\S.*\n[ \t]*-{3,}[ \t]*$", re.MULTILINE)


def _split_docstring_components(docstring: str) -> tuple[str, str | None]:
    """Split a docstring into (description_text, components_yaml_text).

    Looks for a numpy-style "Components" section (see
    ``emc2p.config.DOCSTRING_COMPONENTS_PATTERN``) and pulls its body out
    separately from the rest of the docstring, which becomes the
    description text. Returns ``(docstring, None)`` unchanged if no
    Components section is present.

    Components
    ----------
    - how_parent: emc2p_docstring_parsing
    """
    match = _COMPONENTS_HEADER_RE.search(docstring)
    if match is None:
        return docstring, None

    before = docstring[: match.start()].rstrip()
    rest = docstring[match.end():]
    next_header = _SECTION_HEADER_RE.search(rest)
    if next_header:
        section_text = rest[: next_header.start()]
        after = rest[next_header.start():].lstrip("\n")
    else:
        section_text = rest
        after = ""

    description = "\n\n".join(part for part in (before, after) if part)
    components_yaml = textwrap.dedent(section_text).strip()
    return description, (components_yaml or None)


def _parse_components_yaml(text: str) -> list:
    """Parse a docstring Components section into a list of component entries.

    Returns an empty list if the text fails to parse as YAML or doesn't
    parse to a list (the expected shape for a component list).

    Components
    ----------
    - how_parent: emc2p_docstring_parsing
    """
    try:
        parsed = yaml.safe_load(text)
    except yaml.YAMLError:
        return []
    if not isinstance(parsed, list):
        return []
    return parsed


def _find_iacs_meta(stmts: list) -> dict | None:
    """Return the value of the first __iacs__ = {...} assignment in stmts, or None.

    Components
    ----------
    - how_parent: emc2p_docstring_parsing
    """
    for stmt in stmts[:5]:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and stmt.targets[0].id == "__iacs__"
            and isinstance(stmt.value, ast.Dict)
        ):
            try:
                return ast.literal_eval(stmt.value)
            except (ValueError, TypeError):
                pass
    return None


def _call_target(func: ast.expr) -> str | None:
    """Best-effort dotted name for a Call node's ``func``, or None if unresolvable.

    ``self.foo(...)``/``cls.foo(...)`` drop the leading ``self``/``cls`` (it
    isn't part of any entity's qualified name); other attribute chains and
    bare names are kept as-is for emc2p's entity_ref substring matching to
    resolve later, at derive time. Calls whose target isn't a plain name or
    attribute chain (e.g. ``handlers[0]()`` or ``foo()()``) return None.

    Components
    ----------
    - how_parent: emc2p_call_collection
    """
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts = [func.attr]
        node = func.value
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        parts.append(node.id)
        parts.reverse()
        if parts[0] in ("self", "cls"):
            parts = parts[1:]
        return ".".join(parts) if parts else None
    return None


def _is_constructor_call(target: str) -> bool:
    """Heuristic: PEP 8 class names start with an uppercase letter.

    A call-reachability trace is meant to show callables reaching other
    callables, not "this function builds one of these" -- ``TurnReplay()``
    constructs a ``TurnReplay``, it doesn't call any behavior named
    ``TurnReplay``, so it's not a real edge in that trace. Checked against
    the target's last dotted segment (``spatial.TurnReplay`` is still a
    constructor call) so an attribute-chained construction is caught too.

    Components
    ----------
    - how_parent: emc2p_call_collection
    """
    last_segment = target.rsplit(".", 1)[-1]
    return last_segment[:1].isupper()


class _BodyCollector(ast.NodeVisitor):
    """Collects call/import targets made directly in a node's own body.

    Does not descend into nested function/class definitions -- those get
    their own entity (unless inside a function and undocumented) and their
    own extraction via the outer ``_walk`` recursion, so their
    calls/imports must not double up onto an ancestor's.

    Components
    ----------
    - how_parent: emc2p_call_collection
    """

    def __init__(self):
        self.calls: list[str] = []
        self.imports: list[str] = []

    def visit_Call(self, node: ast.Call) -> None:
        target = _call_target(node.func)
        if target and not _is_constructor_call(target):
            self.calls.append(target)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        self.imports.extend(alias.name for alias in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module:
            self.imports.extend(f"{node.module}.{alias.name}" for alias in node.names)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        pass

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        pass

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        pass


def _collect_body(stmts: list) -> tuple[list[str], list[str]]:
    """Return (calls in first-occurrence order deduped, sorted deduped imports)
    made directly in stmts.

    Calls keep call order (not alphabetical) because that order is real,
    caller-observable information -- see ``_make_components``'s ``seq``
    field and ``architecture_graph.build_call_reachability``'s
    ``call_sequences``, which use it to draw "this call happens before
    that one" arrows a diagram viewer couldn't otherwise recover (Mermaid
    edge order isn't call order, and multiple calls to the same target
    collapse to one edge either way). Imports have no analogous consumer,
    so they stay alphabetical for stable, easy-to-scan output.

    A constructor call (``_is_constructor_call``) is left out of ``calls``
    entirely -- a call-reachability trace is meant to follow callables
    calling other callables, and instantiating a type isn't that.

    See ``_BodyCollector`` for the "directly" scoping rule.

    Components
    ----------
    - how_parent: emc2p_call_collection
    """
    collector = _BodyCollector()
    for stmt in stmts:
        collector.visit(stmt)
    return list(dict.fromkeys(collector.calls)), sorted(set(collector.imports))


def _make_components(
    docstring: str | None,
    iacs_meta: dict | None,
    calls: list[str] | None = None,
    imports: list[str] | None = None,
) -> list | None:
    """Build a component list from a docstring, __iacs__ metadata, calls, and imports.

    Returns None if empty. A docstring's "Components" section (see
    ``_split_docstring_components``) is parsed as YAML and merged into the
    component list rather than the description; it is not included in
    either part of a round trip: it is excluded from the description text,
    and also excluded from manifest export (see
    ``emc2p.dataflows.etl.export_manifest``), since it lives in a Python
    source file rather than a standalone YAML file.

    None means the source states nothing about this construct: no
    docstring, ``__iacs__`` or Components section. ``calls``/``imports``
    don't count, since they are read off the code rather than stated.
    Whether such a construct is an entity all the same is up to
    ``_extract_entities``, which records it with `_undocumented`.

    Each ``calls`` entry carries its own 0-indexed ``seq`` (``calls``'s
    first-occurrence position in the source, see ``_collect_body``) rather
    than being a bare scalar like ``imports`` -- that's what lets
    ``architecture_graph.build_call_reachability`` later recover "this
    entity called A before B" as its own ``call_sequences``, not just the
    unordered set of what it called.

    Components
    ----------
    - how_parent: emc2p_docstring_parsing
    """
    description, components_yaml = (
        _split_docstring_components(docstring) if docstring else (None, None)
    )
    components = []
    if description:
        components.append({"description": description.strip()})
    if iacs_meta:
        for key, value in iacs_meta.items():
            components.append({key: value})
    if components_yaml:
        components.extend(_parse_components_yaml(components_yaml))
    if not components:
        return None
    for seq, target in enumerate(calls or []):
        components.append({"calls": {"value": target, "seq": seq}})
    for target in imports or []:
        components.append({"imports": target})
    return components


def _undocumented(calls: list[str], imports: list[str]) -> list:
    """The components of a construct the source states nothing about: the ``undocumented`` tag, then its calls and imports.

    Components
    ----------
    - how_parent: emc2p_docstring_parsing
    """
    return [
        {"undocumented": None},
        *({"calls": {"value": target, "seq": seq}} for seq, target in enumerate(calls)),
        *({"imports": target} for target in imports),
    ]


def _definitions(stmts: list):
    """Yield the classes and functions `stmts` define in their own scope, those inside ``if``/``try``/``with``/loop blocks included.

    Components
    ----------
    - how_parent: emc2p_python_reading
    """
    for node in stmts:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node
        else:
            yield from _definitions([
                child for child in ast.iter_child_nodes(node)
                if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case))
            ])


def _extract_entities(tree: ast.Module, module_name: str) -> dict:
    """Walk an AST module and return a flat entity-first dict.

    Entity keys are fully-qualified dotted names within the module
    (e.g. ``emc2p.dataflows.etl.load_manifest.MyClass.my_method``).
    Every class, function and method is included, with ``calls``/``imports``
    components for whatever it calls/imports directly in its own body (see
    ``_collect_body``). One with no docstring, ``__iacs__`` or Components
    section also gets the ``undocumented`` tag, which is how a reader or
    page tells it apart. Two kinds of construct are still entities only
    when documented: one nested inside a function, which is part of how that
    function works, and a module that defines no class or function, such
    as an empty ``__init__.py``.

    When one name is defined several times (a property and its setter, a
    fallback in an ``except``), the last documented definition stands for
    it, else the first.
    """
    entities: dict = {}

    def _add(node, qual: str, required: bool) -> None:
        calls, imports = _collect_body(node.body)
        comps = _make_components(
            ast.get_docstring(node), _find_iacs_meta(node.body), calls, imports
        )
        if comps is not None:
            entities[qual] = comps
        elif required and qual not in entities:
            entities[qual] = _undocumented(calls, imports)

    def _walk(stmts: list, prefix: str, in_function: bool) -> None:
        for node in stmts if in_function else _definitions(stmts):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qual = f"{prefix}.{node.name}"
                _add(node, qual, required=not in_function)
                _walk(node.body, qual, in_function or not isinstance(node, ast.ClassDef))

    _add(tree, module_name, required=any(True for _ in _definitions(tree.body)))
    _walk(tree.body, module_name, in_function=False)
    return entities


def parsed_asts(raw_python_strings: dict[str, str]) -> dict[str, ast.Module]:
    """Parse raw Python source text into AST modules, keyed by file identifier.

    Files that fail to parse (e.g. non-Python content, syntax errors) are
    silently dropped.

    Parameters
    ----------
    raw_python_strings : dict[str, str]
        A dict keyed by file identifier, where each value is raw Python
        source text.

    Returns
    -------
    dict[str, ast.Module]
        A dict keyed by file identifier, where each value is the parsed AST
        module for that file's source.

    Components
    ----------
    - how: How is Python source parsed?
    - how_parent: emc2p_python_reading
    """
    result = {}
    for file_id, source in raw_python_strings.items():
        try:
            result[file_id] = ast.parse(source, filename=file_id)
        except SyntaxError:
            continue
    return result


def module_names(parsed_asts: dict[str, ast.Module]) -> dict[str, str]:
    """Derive a dotted module name for each successfully parsed file.

    e.g. ``"emc2p/dataflows/etl/load_python.py"`` becomes
    ``"emc2p.dataflows.etl.load_python"``.

    Components
    ----------
    - how: How is each file's dotted import path found?
    - how_parent: emc2p_python_reading
    """
    return {
        file_id: ".".join(Path(file_id).with_suffix("").parts)
        for file_id in parsed_asts
    }


def raw_entity_first_data(
    parsed_asts: dict[str, ast.Module],
    module_names: dict[str, str],
) -> dict:
    """Extract entity-first dicts from parsed ASTs, keyed by file identifier.

    Extracts an entity from every module, class and function, documented
    or not (see ``_extract_entities`` for the few exceptions). Entity keys
    are fully-qualified dotted names derived from the file identifier (e.g.
    ``emc2p.dataflows.etl.load_manifest.raw_entity_first_data``).

    Parameters
    ----------
    parsed_asts : dict[str, ast.Module]
        A dict keyed by file identifier, where each value is the parsed AST
        module for that file's source, as returned by ``parsed_asts``.
    module_names : dict[str, str]
        A dict keyed by file identifier, where each value is that file's
        dotted module name, as returned by ``module_names``.

    Returns
    -------
    dict
        A dict keyed by file identifier, where each value is the entity-first
        dict of entities extracted from that source.

    Components
    ----------
    - how: How do docstrings and __iacs__ metadata become components?
    """
    result = {}
    for file_id, tree in parsed_asts.items():
        entities = _extract_entities(tree, module_names[file_id])
        if entities:
            result[file_id] = entities
    return result


FINAL_VAR = "raw_entity_first_data"
