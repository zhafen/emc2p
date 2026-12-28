"""Fast unit tests for export_manifest's ordering of time_dimension'd rows.

Rows written in separate ``Registry.merge`` calls each restart their own
``component_index`` at 0, so ``component_index`` alone can't say which of
two rows sharing the same time_dimension value was written last. The
``_seq_{field}`` write-order column can, and the export must agree with it.

Components
----------
- how_parent: TestExportKeepsWriteOrderForTimeTies
"""

import ibis
import pandas as pd

from emc2p.dataflows.etl.export_manifest import entity_first_data


def _spine():
    return ibis.memtable(
        pd.DataFrame(
            {
                "entity_id": ["e1"],
                "value": ["player"],
                "filepath": ["session.yaml"],
                "path": ["session.yaml.player"],
                "display_key": ["player"],
            }
        )
    )


def test_ties_on_time_export_in_write_order_not_component_index():
    # Write 1 (seq 1-3) restated stores at t=1,2,3 (component_index 0-2);
    # write 2 (seq 4-5) corrected t=2 and t=3 (component_index 0-1 again).
    energy = ibis.memtable(
        pd.DataFrame(
            {
                "entity_id": ["player"] * 5,
                "component_index": [0, 1, 2, 0, 1],
                "modifier": [None] * 5,
                "store": [10.0, 20.0, 30.0, 21.0, 31.0],
                "time": [1.0, 2.0, 3.0, 2.0, 3.0],
                "_seq_time": [1, 2, 3, 4, 5],
            }
        )
    )
    component_type = ibis.memtable(
        pd.DataFrame(
            {
                "entity_id": pd.Series([], dtype="string"),
                "component_type": pd.Series([], dtype="string"),
                "skip_on_export": pd.Series([], dtype="bool"),
                "derived": pd.Series([], dtype="bool"),
            }
        )
    )
    spine = _spine()
    out = entity_first_data(
        {"entity_id": spine, "component_type": component_type, "energy": energy}, spine
    )
    ordered = [e for _, e in sorted(out["player"], key=lambda x: x[0])]
    stores = [e["energy"]["store"] for e in ordered]
    assert stores == [10.0, 20.0, 30.0, 21.0, 31.0]
    # The corrected row for each tied time sorts after the stale one.
    for t, newest in ((2.0, 21.0), (3.0, 31.0)):
        tied = [e["energy"]["store"] for e in ordered if e["energy"]["time"] == t]
        assert tied[-1] == newest
