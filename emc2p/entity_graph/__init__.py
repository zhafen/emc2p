"""The front door to every view of a registry: the names other code imports, each defined in a module next to this file.

Components
----------
- how: How do people browse what a registry holds?
- how_parent: emc2p_viewer_foundations
"""

from .change_views import (  # noqa: F401
    _BLOB_URL,
    _HOW_GROUP_LINE,
    _HOW_LINE,
    _add_diff_urls,
    _how_lines_only,
    add_inline_diffs,
    change_signature,
    diff_trees,
    mark_how_only,
)
from .common import (  # noqa: F401
    DATA_PLACEHOLDER,
    _clean,
)
from .drilldown_trees import (  # noqa: F401
    STATE_TYPES,
    _TREE_HIDDEN_FIELDS,
    _TREE_HIDDEN_TYPES,
    _attach_components,
    _mark_current_state,
    _own_indexes,
    _relation_parents,
    _root_ids,
    registry_to_tree,
)
from .graph_view import (  # noqa: F401
    TEMPLATE_PATH,
    _SKIPPED_TYPES,
    registry_to_graph,
    render_graph_html,
    write_graph,
)
from .how_checks import (  # noqa: F401
    _HOW_FIELD_RULES,
    _HOW_STOPWORDS,
    _IRREGULAR,
    _name_stems,
    _option_hows,
    _repo_root,
    _same_word,
    _stem,
    _words,
    audit_how,
    audit_how_tree,
    how_coverage,
    is_undocumented,
)
from .how_tree import (  # noqa: F401
    VALIDATED_TEST_PREFIXES,
    _HOW_TREE_FIELDS,
    _definitions,
    _how_kind,
    _is_validated_location,
    _nearest_stand_in,
    _place_definitions,
    _place_modules,
    _py_module,
    _stand_ins,
    registry_to_how_tree,
    render_how_tree_html,
)
from .tree_page import (  # noqa: F401
    DATA_VIEWER_PATH,
    DATA_VIEWER_PLACEHOLDER,
    HOW_TREE_TEMPLATE_PATH,
    MATH_DIR,
    MATH_PLACEHOLDER,
    _MATH_RE,
    data_viewer_js,
    has_math,
    math_assets_html,
    render_tree_html,
    render_trees_html,
)
