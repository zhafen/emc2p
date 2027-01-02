"""Audit a how graph against the how rules (see emc2p.entity_graph.audit_how).

Usage: uv run python apps/entity_graph/audit_how.py [--structure] [--repo DIR ...] ROOTS MANIFEST_DIR [MANIFEST_DIR ...]

Takes the same ROOTS and paths as build_how_tree.py (``py:DIR`` included).
Each ``--repo DIR`` also checks that every tracked line of that git
checkout has a place in the graph (see emc2p.entity_graph.how_coverage).
Prints one line per violation and exits 1 if there are any. ``--structure``
also prints where the graph and the file structure disagree, which never
changes the exit code (see emc2p.entity_graph.how_structure).

Components
----------
- how: How are the how rules checked from the command line?
- how_parent: emc2p_how_checks
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_how_tree import expand  # noqa: E402

from emc2p.entity_graph import audit_how, how_coverage  # noqa: E402
from emc2p.entity_graph.how_structure import structure_lines  # noqa: E402
from emc2p.registrar import Registrar  # noqa: E402

if __name__ == "__main__":
    args, repos = sys.argv[1:], []
    structure = "--structure" in args
    args = [a for a in args if a != "--structure"]
    while "--repo" in args:
        i = args.index("--repo")
        repos.append(args.pop(i + 1))
        args.pop(i)
    root, manifests = args[0], expand(args[1:])
    registry = Registrar.from_manifest(manifests).registry
    tree, found = audit_how(registry, root=None if root == "-" else root.split(","))
    for v in found:
        loc = tree["nodes"].get(v["id"], {}).get("location") or ""
        print(f"{v['rule']:16} {v['name']} [{loc}]: {v['question']!r} ({v['detail']})")
    asked = sum(1 for n in tree["nodes"].values() if n.get("question"))
    print(f"{len(found)} violation(s) across {asked} questions")
    missing = how_coverage(registry, tree, repos) if repos else []
    for m in missing:
        print(f"{'uncovered':16} {m['file']} ({m['lines']} lines)")
    if repos:
        print(f"{len(missing)} file(s), {sum(m['lines'] for m in missing)} line(s) with no place in the graph")
    if structure:
        print(*structure_lines(registry, tree), sep="\n")
    sys.exit(1 if found or missing else 0)
