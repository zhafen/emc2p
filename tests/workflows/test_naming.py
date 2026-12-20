"""Tests for NameEntity and name_entity: blend rules, a fake word source, hand edits and the registrar write.

Components
----------
- how: How are word blending, picking a label and recording the label checked?
- how_parent: emc2p_workflow_tests
"""

import numpy as np
import pytest

from emc2p.workflows import COMBINATION_RULES, NameEntity, name_entity, use_name_entity
from emc2p.workflows.naming import front_a_back_b, front_b_back_a, syllable_a_whole_b

WORDS = ["owing", "verzek", "anois", "cohes", "dollars", "appris", "instituciones", "termites"]


def test_blend_rules():
    assert front_a_back_b("owing", "verzek") == "Owzek"
    assert front_a_back_b("instituciones", "termites") == "Institites"
    assert front_a_back_b("ab", "cdef") == "Abef"  # at least two letters of a
    assert front_b_back_a("owing", "verzek") == "Vering"
    assert syllable_a_whole_b("termites", "owing") == "Terowing"
    assert set(COMBINATION_RULES) == {"front_a_back_b", "front_b_back_a", "syllable_a_whole_b"}


def test_pairs_are_drawn_like_the_original_name_script():
    ne = NameEntity(words=WORDS)
    out = ne(count=4, seed=19)
    pairs = [list(p) for p in np.random.default_rng(19).choice(WORDS, size=(4, 2), replace=False)]
    firsts = [o for o in out["options"] if o["rule"] == "front_a_back_b"]
    assert [o["words"] for o in firsts] == pairs
    assert all(o["name"] == front_a_back_b(*o["words"]) for o in firsts)
    assert len(out["options"]) == 12  # every rule per pair (no duplicate names here)


def test_word_source_can_be_a_callable_taking_the_encoding():
    seen = []
    ne = NameEntity(words=lambda enc: seen.append(enc) or WORDS)
    ne(count=1, seed=0, encoding="cl100k_base")
    assert seen == ["cl100k_base"]


def test_too_few_words_is_an_error():
    assert "need at least" in NameEntity(words=WORDS[:3])(count=2, seed=0)["error"]


def test_name_guidelines_cover_the_agreed_criteria():
    criteria = " ".join(c["criterion"] for c in
                        NameEntity(words=WORDS)(count=1, seed=0)["rating_guidelines"]["criteria"]).lower()
    for label in ("sounds good", "does not sound good", "overly serious", "slightly humorous",
                  "meaning is makeable"):
        assert label in criteria


def test_names_are_scored_by_pros_minus_cons_and_select_names_entity_id():
    ne = NameEntity(words=WORDS)
    run = ne(count=2, seed=0)
    assert run["rating_guidelines"]["scoring"] == "pros_cons"
    a, b = run["options"][0]["id"], run["options"][1]["id"]
    out = ne(ratings=[{"option_id": a, "pros": ["sounds good"], "cons": ["overly serious"]},
                      {"option_id": b, "pros": ["sounds good", "meaning is makeable"]}])
    assert [(o["id"], o["score"]) for o in out["ranked"]] == [(b, 2.0), (a, 0.0)]
    assert out["ranked"][1]["cons"] == ["overly serious"]
    assert "entity_id" in out["next"]


def test_full_flow_with_hand_edited_name():
    ne = use_name_entity(words=WORDS)
    assert name_entity()["workflow"] == "name_entity"
    run = name_entity(count=3, seed=19)
    target = run["options"][1]
    name_entity(ratings=[{"option_id": target["id"], "pros": ["sounds good"], "rationale": "Sounds like a god."}])
    out = name_entity(option_id=target["id"], entity_id="instes", name="Instes")
    sel = out["selection"]
    assert sel["name"] == "Instes" and sel["generated_name"] == target["name"] != "Instes"
    assert sel["source_words"] == target["words"] and sel["option_id"] == target["id"]
    assert ne.names["instes"] == {k: v for k, v in sel.items() if k != "option_id"}


def test_select_without_entity_id_matches_no_step():
    use_name_entity(words=WORDS)
    name_entity(count=1, seed=0)
    assert "matches no step" in name_entity(option_id="o1")["error"]


def test_yaml_attaches_to_an_existing_entity_through_same_as():
    rec = {"entity_id": "instes", "name": "Instes", "generated_name": "Institites", "rule": "front_a_back_b",
           "run_id": "run-1", "source_words": ["instituciones", "termites"]}
    import yaml

    plain = yaml.safe_load(NameEntity(words=WORDS).to_yaml(rec))
    assert list(plain) == ["instes"] and plain["instes"][0]["name"]["value"] == "Instes"
    assert [r["name_source"]["word"] for r in plain["instes"][1:]] == ["instituciones", "termites"]
    linked = yaml.safe_load(NameEntity(words=WORDS).to_yaml(rec, target="abc123"))
    (rows,) = linked.values()
    assert rows[0] == {"same_as": {"target_entity_id": "abc123"}}


@pytest.mark.slow
def test_select_writes_name_and_source_words_to_the_registrar():
    from emc2p.registrar import Registrar

    r = Registrar()
    r.update(yaml_strings={"world": "instes:\n- description: a god\n"})
    eid = r.registry.get_entity_id("instes")
    ne = NameEntity(words=WORDS, registrar=r)
    ne(count=4, seed=19)
    out = ne(option_id="o1", entity_id="instes", name="Instes")
    assert out["selection"]["registry_entity_id"] == eid
    names = r.get("name").execute()
    assert list(names["entity_id"]) == [eid] and list(names["value"]) == ["Instes"]
    words = r.get("name_source").execute()
    assert set(words["entity_id"]) == {eid} and len(words) == 2


@pytest.mark.slow
def test_default_word_source_reproduces_the_original_god_names():
    pytest.importorskip("tiktoken")
    try:
        out = NameEntity()(count=4, seed=19)
    except Exception as e:  # vocabulary download unavailable
        pytest.skip(f"tiktoken vocabulary unavailable: {e}")
    if "error" in out:
        pytest.skip(out["error"])
    names = [o["name"] for o in out["options"] if o["rule"] == "front_a_back_b"]
    assert names == ["Owzek", "Anhes", "Dolris", "Institites"]


def test_taste_is_judged_directly_before_meaning_is_reasoned():
    g = NameEntity(words=WORDS)(count=1, seed=0)
    judge = {c["criterion"].split(":")[0]: c["judge"] for c in g["rating_guidelines"]["criteria"]}
    assert judge == {"Sound": "direct", "Tone": "direct", "Meaning": "reasoned"}
    first, then = g["rating_guidelines"]["procedure"][:2]
    assert "'direct'" in first and "without" in first and "'reasoned'" in then
    assert "procedure" in g["next"]


def test_rules_limit_the_blends_so_count_is_exact():
    ne = NameEntity(words=WORDS)
    g = ne(count=2, seed=0, rules="front_a_back_b")
    assert len(g["options"]) == 2 and {o["rule"] for o in g["options"]} == {"front_a_back_b"}
    strip = lambda opts: [(o["words"], o["name"]) for o in opts]
    assert strip(g["options"]) == strip(ne(count=2, seed=0)["options"][::3])
    assert "unknown rules" in ne(count=2, seed=0, rules="nope")["error"]
