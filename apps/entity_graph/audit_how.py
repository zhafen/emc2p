"""Audit a how graph against the how rules (see emc2p.entity_graph.audit_how_tree).

Usage: uv run python apps/entity_graph/audit_how.py ROOTS MANIFEST_DIR [MANIFEST_DIR ...]

Takes the same ROOTS and paths as build_how_tree.py (``py:DIR`` included).
Prints one line per violation and exits 1 if there are any.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_how_tree import expand  # noqa: E402

from emc2p.entity_graph import audit_how_tree, registry_to_how_tree  # noqa: E402
from emc2p.registrar import Registrar  # noqa: E402

if __name__ == "__main__":
    root, manifests = sys.argv[1], expand(sys.argv[2:])
    tree = registry_to_how_tree(Registrar.from_manifest(manifests).registry,
                                root=None if root == "-" else root.split(","))
    found = audit_how_tree(tree)
    for v in found:
        loc = tree["nodes"][v["id"]].get("location") or ""
        print(f"{v['rule']:16} {v['name']} [{loc}]: {v['question']!r} ({v['detail']})")
    asked = sum(1 for n in tree["nodes"].values() if n.get("question"))
    print(f"{len(found)} violation(s) across {asked} questions")
    sys.exit(1 if found else 0)
