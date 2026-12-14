"""Central configuration for tunable emc2p behavior.

Holds the pattern used to identify a YAML-bearing "Components" section
within a Python docstring (see ``emc2p.dataflows.etl.load_python``; a regex
matched against a numpy-style section header: a "Components" line
underlined with dashes), and the how-graph audit's sibling limit (see
``emc2p.entity_graph.audit_how_tree``).

Components
----------
- how: How are tunable settings kept in one place?
- how_parent: emc2p_derivation
"""

DOCSTRING_COMPONENTS_PATTERN = r"^[ \t]*Components[ \t]*\n[ \t]*-{3,}[ \t]*$"

# How-graph audit: the most children any node may have; a node with more
# should be broken up into further subtrees.
HOW_MAX_CHILDREN = 5
