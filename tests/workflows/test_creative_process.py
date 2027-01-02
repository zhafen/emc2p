"""Tests for CreativeProcess: generate, rate and select with a toy subclass and fixed seeds.

Components
----------
- how: How is the draw, judge and keep cycle checked end to end?
- how_parent: tests.workflows.__init__
"""

import pytest

from emc2p.workflows import CreativeProcess, InMemoryStore


class Colors(CreativeProcess):
    name = "pick_color"

    def make_options(self, rng, args):
        return [{"color": str(c)} for c in rng.choice(["red", "green", "blue", "teal", "plum"], args.count,
                                                     replace=False)]

    def rating_guidelines(self):
        return ["Calm colors fit best."]

    def apply_selection(self, run, option, args):
        return {"color": option["color"]}


def test_creative_process_is_abstract():
    with pytest.raises(TypeError):
        CreativeProcess()


def test_generate_is_reproducible_and_returns_guidelines():
    a, b = Colors()(count=3, seed=7), Colors()(count=3, seed=7)
    assert a["options"] == b["options"] and a["seed"] == 7
    assert [o["id"] for o in a["options"]] == ["o1", "o2", "o3"]
    assert a["rating_guidelines"]["criteria"] == ["Calm colors fit best."]
    assert a["rating_guidelines"]["scale"] == {"min": 1, "max": 10, "higher_is_better": True}
    assert a["run_id"] == "run-1" and "ratings=" in a["next"]


def test_generate_without_seed_reports_the_seed_used():
    c = Colors()
    out = c(count=2)
    assert isinstance(out["seed"], int)
    assert Colors()(count=2, seed=out["seed"])["options"] == out["options"]


def test_rate_ranks_by_score_and_lists_unrated():
    c = Colors()
    c(count=3, seed=1)
    out = c(ratings=[{"option_id": "o1", "score": 3, "rationale": "loud"},
                     {"option_id": "o3", "score": 9, "rationale": "calm"}])
    assert [o["id"] for o in out["ranked"]] == ["o3", "o1"]
    assert out["ranked"][0]["rationale"] == "calm" and out["unrated"] == ["o2"]
    assert "'o3'" in out["next"]


def test_rate_rejects_unknown_ids_and_out_of_scale_scores():
    c = Colors()
    c(count=2, seed=1)
    assert "unknown option_id" in c(ratings=[{"option_id": "o9", "score": 5}])["error"]
    assert "outside" in c(ratings=[{"option_id": "o1", "score": 11}])["error"]


def test_run_id_defaults_to_the_latest_run():
    store = InMemoryStore()
    c = Colors(store)
    first = c(count=2, seed=1)
    second = c(count=2, seed=2)
    c(ratings=[{"option_id": "o1", "score": 5}])
    assert store.runs[second["run_id"]]["ratings"] and not store.runs[first["run_id"]]["ratings"]
    c(ratings=[{"option_id": "o2", "score": 6}], run_id=first["run_id"])
    assert store.runs[first["run_id"]]["ratings"]["o2"]["score"] == 6


def test_select_applies_and_stores_the_choice():
    store = InMemoryStore()
    c = Colors(store)
    run = c(count=3, seed=4)
    out = c(option_id="o2")
    assert out["selection"] == {"option_id": "o2", "color": run["options"][1]["color"]}
    assert store.get_run()["selection"] == out["selection"]


def test_steps_before_generate_explain_what_to_do():
    assert "generate step first" in Colors()(ratings=[])["error"]
