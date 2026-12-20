"""Naming as a creative process: blend random word pairs into names, rate them, give one to an entity.

The word source is the whole-word tokens of a tokenizer vocabulary
(tiktoken's ``o200k_base`` by default): every token that is a space
followed by lowercase letters only, six or more characters long counting
the space. Pairs of distinct words are drawn with a seeded NumPy RNG
exactly as an earlier one-off name script drew them (seed 19 gave
owing + verzek -> Owzek), and each pair is offered through every
`COMBINATION_RULES` entry. tiktoken is optional (the ``naming`` extra) and
imported only when the default word source is used; pass ``words`` (a list,
or a callable taking the encoding name) to use any other source.

`name_entity` is the one function an agent calls repeatedly: with no
arguments it describes the workflow, then generate, rate and select.

Components
----------
- how: How does a registry record get a label blended from random words and judged for fit before being kept?
- how_parent: creative.CreativeProcess
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, ClassVar, Sequence

import numpy as np

from emc2p.workflows.base import Step, arg
from emc2p.workflows.creative import CreativeProcess, CreativeStore, GenerateArgs, SelectArgs


@lru_cache(maxsize=4)
def vocabulary_words(encoding: str = "o200k_base") -> tuple[str, ...]:
    """Return the whole lowercase words in a tokenizer's vocabulary, in token id order.

    Needs tiktoken (the ``naming`` extra); the vocabulary downloads on first use.

    Components
    ----------
    - how: How is a random-word dictionary taken from a tokenizer?
    - how_parent: NameEntity.word_list
    """
    try:
        import tiktoken
    except ImportError as e:  # pragma: no cover - depends on the environment
        raise ImportError("the default word source needs tiktoken: install emc2p[naming], "
                          "or pass words=[...] to NameEntity") from e
    enc = tiktoken.get_encoding(encoding)
    words = []
    for i in range(enc.n_vocab):
        try:
            token = enc.decode_single_token_bytes(i).decode("ascii")
        except (KeyError, UnicodeDecodeError):
            continue
        rest = token[1:]
        if token.startswith(" ") and rest.isalpha() and rest.islower() and len(token) >= 6:
            words.append(rest)
    return tuple(words)


def _first_syllable(word: str) -> str:
    """Leading consonants, the first vowel run, and one following consonant (``termites`` -> ``ter``).

    Components
    ----------
    - how: How is a word's opening sound found?
    - how_parent: syllable_a_whole_b
    """
    m = re.match(r"[^aeiouy]*[aeiouy]+[^aeiouy]?", word)
    return m.group(0) if m else word


def front_a_back_b(a: str, b: str) -> str:
    """Join the first half of ``a`` (at least two letters) to the second half of ``b``.

    Components
    ----------
    - how: How does the opening of one word meet the ending of another?
    - how_parent: NameEntity.make_options
    """
    return (a[: max(2, len(a) // 2)] + b[len(b) // 2 :]).capitalize()


def front_b_back_a(a: str, b: str) -> str:
    """The same blend with the words swapped: front half of ``b``, back half of ``a``.

    Components
    ----------
    - how: How is the opposite pairing of halves offered too?
    - how_parent: NameEntity.make_options
    """
    return front_a_back_b(b, a)


def syllable_a_whole_b(a: str, b: str) -> str:
    """Put the first syllable (roughly) of ``a`` in front of the whole of ``b``.

    Components
    ----------
    - how: How can one word lend just an opening sound to another, unshortened word?
    - how_parent: NameEntity.make_options
    """
    return (_first_syllable(a) + b).capitalize()


COMBINATION_RULES: dict[str, Callable[[str, str], str]] = {
    "front_a_back_b": front_a_back_b,
    "front_b_back_a": front_b_back_a,
    "syllable_a_whole_b": syllable_a_whole_b,
}

NAME_GUIDELINES = [
    {"criterion": "Sound: pro 'sounds good' if the name sounds good said aloud; otherwise con 'does not "
                  "sound good'.", "judge": "direct"},
    {"criterion": "Tone: con 'overly serious' if the name is overly serious; pro 'slightly humorous' if it "
                  "carries a hint of humor. Neither if neutral.", "judge": "direct"},
    {"criterion": "Meaning: pro 'meaning is makeable' if meaning can be made out of the combination of the "
                  "source words (in whatever language each is), as a name for the entity. No con: a name "
                  "without makeable meaning just earns no pro.", "judge": "reasoned"},
]


@dataclass(kw_only=True)
class NameGenerateArgs(GenerateArgs):
    """Arguments of the naming ``generate`` step: the generic ones plus a tokenizer encoding.

    Components
    ----------
    - how: How is a tokenizer vocabulary chosen alongside the draw size and seed?
    - how_parent: NameEntity.make_options
    """

    count: int = arg("How many word pairs to draw; each pair is offered through every combination rule in "
                     "rules.", 8)
    encoding: str = arg("tiktoken encoding whose vocabulary supplies the words.", "o200k_base")
    rules: str | None = arg("Comma-separated combination rules to use (front_a_back_b, front_b_back_a, "
                            "syllable_a_whole_b); omit for all. One rule gives exactly count options.", None)


@dataclass(kw_only=True)
class NameSelectArgs(SelectArgs):
    """Arguments of the naming ``select`` step: the option, the entity to name and an optional hand edit.

    Components
    ----------
    - how: How are the target entity and any hand edit of the label passed in?
    - how_parent: NameEntity.apply_selection
    """

    entity_id: str = arg("The entity receiving the name (its id or name in the registry).")
    name: str | None = arg("Hand-edited final name, if the option's name was changed (e.g. Institites -> Instes); "
                           "recorded alongside the option it came from.", None)


class NameEntity(CreativeProcess):
    """Name an entity: random word pairs blended by named rules, rated for fit, the chosen one stored.

    ``words``: a list of words, or a callable taking the encoding name and
    returning one (default: `vocabulary_words`). ``registrar``: if given,
    ``select`` also writes the name (component ``name_component``) and one
    row per source word (``source_component``) onto the entity through
    ``registrar.update``.

    Components
    ----------
    - how: How does an agent pick a fitting label for an entity from random word blends?
    """

    name: ClassVar[str] = "name_entity"
    scoring: ClassVar[str] = "pros_cons"
    purpose: ClassVar[str] = ("Name an entity: draw random word pairs and the names they blend into, rate each "
                              "name for fit against the guidelines, then give the best one to the entity.")
    steps: ClassVar[tuple[Step, ...]] = (
        CreativeProcess.steps[0].with_args(NameGenerateArgs, summary="Draw word pairs and the names they blend "
                                           "into (one option per pair and combination rule), with guidelines "
                                           "for rating names."),
        CreativeProcess.steps[1],
        CreativeProcess.steps[2].with_args(NameSelectArgs, summary="Give the chosen name (or a hand-edited form "
                                           "of it) to the entity, with its source words."),
    )
    name_component: ClassVar[str] = "name"
    source_component: ClassVar[str] = "name_source"

    def __init__(self, store: CreativeStore | None = None,
                 words: Sequence[str] | Callable[[str], Sequence[str]] | None = None,
                 registrar: Any = None) -> None:
        super().__init__(store)
        self.words = words if words is not None else vocabulary_words
        self.registrar = registrar
        self.names: dict[str, dict] = {}

    def word_list(self, encoding: str) -> Sequence[str]:
        """The words to draw from for ``encoding``.

        Components
        ----------
        - how: How is the pool of words found for a given encoding?
        """
        return self.words(encoding) if callable(self.words) else self.words

    def make_options(self, rng: np.random.Generator, args: NameGenerateArgs) -> list[dict]:
        """Draw ``count`` distinct word pairs and offer each through every combination rule.

        Components
        ----------
        - how: How are random word pairs and every way of blending each pair laid out as candidates?
        """
        words = list(self.word_list(args.encoding))
        if len(words) < 2 * args.count:
            raise ValueError(f"need at least {2 * args.count} words for count={args.count}, have {len(words)}")
        names = [r.strip() for r in args.rules.split(",") if r.strip()] if args.rules else list(COMBINATION_RULES)
        unknown = [r for r in names if r not in COMBINATION_RULES]
        if unknown or not names:
            raise ValueError(f"unknown rules {unknown}; choose from {', '.join(COMBINATION_RULES)}")
        rules = {r: COMBINATION_RULES[r] for r in names}
        options = []
        for a, b in rng.choice(words, size=(args.count, 2), replace=False):
            a, b, seen = str(a), str(b), set()
            for rule, combine in rules.items():
                name = combine(a, b)
                if name not in seen:
                    seen.add(name)
                    options.append({"words": [a, b], "rule": rule, "name": name})
        return options

    def rating_guidelines(self) -> list[dict]:
        """The criteria a name is rated on: sound and tone by impression, meaning by reasoning.

        Components
        ----------
        - how: How is a candidate label judged?
        """
        return list(NAME_GUIDELINES)

    def apply_selection(self, run: dict, option: dict, args: NameSelectArgs) -> dict:
        """Record the name (hand-edited form if given) and source words for the entity, and in the registrar if any.

        Components
        ----------
        - how: How does the kept label land on the entity, together with the words behind the label?
        """
        record = {"entity_id": args.entity_id, "name": args.name or option["name"],
                  "generated_name": option["name"], "source_words": list(option["words"]),
                  "rule": option["rule"], "run_id": run["run_id"]}
        self.names[args.entity_id] = record
        if self.registrar is not None:
            target = self.registrar.registry.get_entity_id(args.entity_id)
            self.registrar.update(yaml_strings={f"name_entity:{args.entity_id}": self.to_yaml(record, target)})
            record["registry_entity_id"] = target or self.registrar.registry.get_entity_id(args.entity_id)
        return record

    def to_yaml(self, record: dict, target: str | None = None) -> str:
        """The entity-centered YAML that writes ``record`` onto its entity.

        With ``target`` (the entity's id in the registry) the rows attach to
        that existing entity through ``same_as``; without it they create an
        entity named ``record["entity_id"]``.

        Components
        ----------
        - how: How is a naming record phrased as authored data for a registry?
        """
        import yaml

        name = {"value": record["name"], "generated": record["generated_name"], "rule": record["rule"],
                "run_id": record["run_id"]}
        rows = [{self.name_component: name}] + [{self.source_component: {"word": w}} for w in record["source_words"]]
        key = record["entity_id"]
        if target is not None:
            rows.insert(0, {"same_as": {"target_entity_id": target}})
            key = f"{key}_naming_{record['run_id']}"
        return yaml.safe_dump({key: rows}, sort_keys=False)


_default: NameEntity | None = None


def use_name_entity(action: NameEntity | None = None, **kwargs: Any) -> NameEntity:
    """Set the `NameEntity` that `name_entity` drives (or build one from ``kwargs``) and return it.

    Components
    ----------
    - how: How is the shared naming instance swapped, e.g. for a registrar-backed one?
    - how_parent: naming.name_entity
    """
    global _default
    _default = action if action is not None else NameEntity(**kwargs)
    return _default


def name_entity(**kwargs: Any) -> dict:
    """The one naming call: no arguments describe the workflow; generate, rate or select arguments run that step.

    - ``name_entity()``: the workflow and every step's arguments.
    - ``name_entity(count=8, seed=None, encoding="o200k_base")``: name options plus rating guidelines.
    - ``name_entity(ratings=[{"option_id", "score", "rationale"}, ...], run_id=None)``: store ratings.
    - ``name_entity(option_id=..., entity_id=..., name=None, run_id=None)``: give the name to the entity.

    Drives a module-level `NameEntity` (see `use_name_entity`).

    Components
    ----------
    - how: How does an agent reach every stage of labeling through one repeated call?
    """
    return (_default or use_name_entity())(**kwargs)
