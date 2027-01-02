"""Small things that every view of a registry needs: empty values cleaned up, and where data goes in a page.

Components
----------
- how: How do all views treat empty values and page data alike?
- how_parent: emc2p_viewer_foundations
"""

from __future__ import annotations

import math
from typing import Any

DATA_PLACEHOLDER = "/*__DATA__*/null"


def _clean(v: Any) -> Any:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if hasattr(v, "item"):
        v = v.item()
    return v.isoformat() if hasattr(v, "isoformat") else v
