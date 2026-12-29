"""The template for creative work: draw options at random, rate each for fit, select the best.

Creativity, modeled crudely: combine concepts at random (``generate``),
judge each combination against a fitting function the agent applies by
following guidelines (``rate``), then keep the best one (``select``).
Specific processes (e.g. `emc2p.workflows.naming.NameEntity`) subclass
`CreativeProcess`, supplying how options are made, what fit means and
what applying a choice does; the steps and their dispatch are reused.

With an image maker (`emc2p.workflows.images`) a process gains an optional
``picture`` step, which has an outside model draw chosen options, so they
can be looked at before they are rated. It is off by default, as it costs money.

Runs, options, ratings and selections go through a small `CreativeStore`
interface; `InMemoryStore` is the default.

Components
----------
- how: How is open-ended work broken into random drafts, judged drafts and a kept draft?
- how_parent: base.WorkflowAction
"""

from __future__ import annotations

import secrets
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import MISSING, dataclass, fields
from pathlib import Path
from typing import Any, ClassVar

import numpy as np

from emc2p.workflows.base import Step, WorkflowAction, arg
from emc2p.workflows.images import ImageError, ImageMaker


class CreativeStore(ABC):
    """Where a creative process keeps each run: its seed, options, ratings and selection.

    A run is a plain dict: ``run_id``, ``seed``, ``options`` (each with an
    ``id``), ``ratings`` (option id -> ``{score, rationale}``) and
    ``selection`` (None until one is made).

    Components
    ----------
    - how: How are drafts, scores and the final choice kept between calls?
    """

    @abstractmethod
    def new_run_id(self) -> str:
        """Return an id no earlier run in this store has used.

        Components
        ----------
        - how: How is each draw told apart from earlier draws?
        """

    @abstractmethod
    def save_run(self, run: dict) -> None:
        """Store (or replace) ``run`` under ``run["run_id"]``.

        Components
        ----------
        - how: How is a draw written down?
        """

    @abstractmethod
    def get_run(self, run_id: str | None = None) -> dict:
        """Return the run ``run_id``, or the latest run when None; KeyError if there is none.

        Components
        ----------
        - how: How is a stored draw read back, the latest by default?
        """


class InMemoryStore(CreativeStore):
    """A `CreativeStore` holding runs in a dict for the life of the process.

    Components
    ----------
    - how: How are runs kept when nothing needs to outlast the process?
    - how_parent: CreativeStore
    """

    def __init__(self) -> None:
        self.runs: dict[str, dict] = {}

    def new_run_id(self) -> str:
        return f"run-{len(self.runs) + 1}"

    def save_run(self, run: dict) -> None:
        self.runs[run["run_id"]] = run

    def get_run(self, run_id: str | None = None) -> dict:
        if run_id is None:
            if not self.runs:
                raise KeyError("no runs yet: call the generate step first")
            return list(self.runs.values())[-1]
        if run_id not in self.runs:
            raise KeyError(f"unknown run_id {run_id!r}; known: {list(self.runs)}")
        return self.runs[run_id]


@dataclass(kw_only=True)
class GenerateArgs:
    """Arguments of the ``generate`` step.

    Components
    ----------
    - how: How are the size and seed of a draw specified?
    - how_parent: CreativeProcess.generate
    """

    count: int = arg("How many options to draw.", 8)
    seed: int | None = arg("Random seed; omit for a fresh one. The seed used is returned, so a run can be repeated.",
                           None)


@dataclass(kw_only=True)
class PictureArgs:
    """Arguments of the ``picture`` step.

    Components
    ----------
    - how: How are the candidates worth paying a picture for named?
    - how_parent: CreativeProcess.picture
    """

    picture_ids: list = arg("Ids of the options to make a picture of, e.g. [o1, o4]. Each picture costs money.")
    again: bool = arg("True to make a new picture of an option that has one; otherwise its picture is kept, for free.",
                      False)
    run_id: str | None = arg("The run the options came from; omit for the latest run.", None)


@dataclass(kw_only=True)
class RateArgs:
    """Arguments of the ``rate`` step.

    Components
    ----------
    - how: How are scores handed in, and for which draw?
    - how_parent: CreativeProcess.rate
    """

    ratings: list = arg("One dict per rated option: {option_id, score, rationale}, or {option_id, pros, cons, "
                        "rationale} when the guidelines' scoring is pros_cons (score = number of pros minus "
                        "number of cons). rationale is one short sentence.")
    run_id: str | None = arg("The run the options came from; omit for the latest run.", None)


@dataclass(kw_only=True)
class SelectArgs:
    """Arguments of the ``select`` step.

    Components
    ----------
    - how: How is the kept candidate identified?
    - how_parent: CreativeProcess.select
    """

    option_id: str = arg("Id of the chosen option.")
    run_id: str | None = arg("The run the option came from; omit for the latest run.", None)


class CreativeProcess(WorkflowAction, ABC):
    """Draw options with a seeded RNG, have the agent rate them against guidelines, apply the best.

    Subclasses implement `make_options`, `rating_guidelines` and
    `apply_selection`, and may swap a step's arguments with
    ``Step.with_args`` (e.g. to require a target for ``select``).

    ``image_maker`` and ``picture_dir`` (where the pictures are written) turn
    on the ``picture`` step, between ``generate`` and ``rate``. Subclasses
    say what a picture shows with `picture_prompt` and `picture_references`.

    Components
    ----------
    - how: How does an agent turn random combinations of concepts into one chosen result?
    """

    name: ClassVar[str] = "creative_process"
    purpose: ClassVar[str] = ("Draw options at random, rate each for fit against the guidelines, "
                              "then select the best fit.")
    score_scale: ClassVar[tuple[float, float]] = (1, 10)
    scoring: ClassVar[str] = "scale"  # or "pros_cons": +1 per pro, -1 per con, no fixed scale
    steps: ClassVar[tuple[Step, ...]] = (
        Step("generate", "Draw a set of options at random, with guidelines for rating them.", GenerateArgs,
             "generate", "run_id, seed, options (each with an id), rating_guidelines, next"),
        Step("rate", "Store a score and rationale for each option; get the options ranked.", RateArgs,
             "rate", "run_id, ranked options, unrated option ids, next"),
        Step("select", "Apply the chosen option.", SelectArgs, "select", "run_id, selection, next"),
    )

    picture_step: ClassVar[Step] = Step(
        "picture", "Optional: have an image model draw chosen options, to look at them before rating.", PictureArgs,
        "picture", "run_id, pictures (option id, path of the file, provider, model, prompt), next")
    max_pictures: ClassVar[int] = 4  # per call, since each one is paid for

    def __init__(self, store: CreativeStore | None = None, *, image_maker: ImageMaker | None = None,
                 picture_dir: Path | str | None = None) -> None:
        self.store = store if store is not None else InMemoryStore()
        if image_maker is not None and picture_dir is None:
            raise ValueError("image_maker needs a picture_dir to write the pictures to")
        self.image_maker, self.picture_dir = image_maker, picture_dir
        if image_maker is not None:
            self.steps = (self.steps[0], self.picture_step, *self.steps[1:])

    @abstractmethod
    def make_options(self, rng: np.random.Generator, args: Any) -> list[dict]:
        """Return the drawn options (without ids), using only ``rng`` for randomness.

        Components
        ----------
        - how: How does a specific process combine concepts into candidates?
        - how_parent: CreativeProcess.generate
        """

    @abstractmethod
    def rating_guidelines(self) -> list[str]:
        """Return the criteria an option is rated against, one per string.

        Components
        ----------
        - how: How does a specific process define fit?
        - how_parent: CreativeProcess.generate
        """

    @abstractmethod
    def apply_selection(self, run: dict, option: dict, args: Any) -> dict:
        """Apply the chosen ``option`` and return what was recorded.

        Components
        ----------
        - how: How does a specific process act on the kept candidate?
        - how_parent: CreativeProcess.select
        """

    def picture_prompt(self, option: dict, args: Any) -> str:
        """Return what the image model is asked to draw for ``option``: its ``text`` unless a subclass says more.

        Components
        ----------
        - how: How is a candidate put into words for the image model?
        - how_parent: CreativeProcess.picture
        """
        if not option.get("text"):
            raise ValueError(f"{type(self).__name__} must define picture_prompt: its options have no text")
        return option["text"]

    def picture_references(self, option: dict, args: Any) -> Sequence[Path | str]:
        """Return picture files for the image model to follow (they are sent to the provider); none by default.

        Components
        ----------
        - how: How is a picture kept in line with pictures that exist already?
        - how_parent: CreativeProcess.picture
        """
        return ()

    def generate(self, args: GenerateArgs) -> dict:
        """Draw options with a seeded RNG, give each an id, store the run and return the options with guidelines.

        Components
        ----------
        - how: How are candidates drawn reproducibly and handed over with the criteria for judging?
        """
        if args.count < 1:
            raise ValueError("count must be at least 1")
        seed = args.seed if args.seed is not None else secrets.randbits(32)
        options = self.make_options(np.random.default_rng(seed), args)
        options = [{"id": f"o{i}", **o} for i, o in enumerate(options, 1)]
        run = {"run_id": self.store.new_run_id(), "seed": seed, "options": options, "ratings": {},
               "selection": None}
        self.store.save_run(run)
        lo, hi = self.score_scale
        if self.scoring == "pros_cons":
            how = {"scoring": "pros_cons", "rule": "+1 for every pro, -1 for every con; higher is better"}
            form = "{option_id, pros: [...], cons: [...], rationale}"
        else:
            how = {"scale": {"min": lo, "max": hi, "higher_is_better": True}}
            form = f"{{option_id, score ({lo}-{hi}), rationale}}"
        pictures = "" if self.image_maker is None else (
            f" To look at some first, call with picture_ids=[...], at most {self.max_pictures} a call; each costs money.")
        return {
            "run_id": run["run_id"], "seed": seed, "options": options,
            "rating_guidelines": {**how, "criteria": self.rating_guidelines()},
            "next": (f"Rate every option against the criteria: call again with ratings=[{form}, ...] "
                     f"(run_id={run['run_id']!r} optional).{pictures}"),
        }

    def picture(self, args: PictureArgs) -> dict:
        """Have the image maker draw the named options, writing each file down on its option as soon as it is made.

        A failure stops the step; pictures made before it are kept, so the
        same call can be repeated without paying for them again.

        Components
        ----------
        - how: How are candidates made visible before being judged?
        """
        run = self.store.get_run(args.run_id)
        ids = list(dict.fromkeys(str(i) for i in args.picture_ids)) if isinstance(args.picture_ids, list) else []
        if not 1 <= len(ids) <= self.max_pictures:
            raise ValueError(f"picture_ids must list 1 to {self.max_pictures} option ids, got {args.picture_ids!r}")
        options = {o["id"]: o for o in run["options"]}
        if unknown := [i for i in ids if i not in options]:
            raise ValueError(f"unknown option ids {unknown} in run {run['run_id']!r}")
        todo = [i for i in ids if args.again is True or "picture" not in options[i]]
        asks = {i: (self.picture_prompt(options[i], args), self.picture_references(options[i], args)) for i in todo}
        for i, (prompt, references) in asks.items():
            try:
                made = self.image_maker.make(prompt, references)
            except ImageError as e:
                done = todo[:todo.index(i)]
                raise ImageError(f"no picture of {i}: {e}. " + (f"Made and kept: {', '.join(done)}." if done else
                                                                "None was made in this call.")) from None
            path = made.save(self.picture_dir, f"{run['run_id']}_{i}")
            options[i] = options[i] | {"picture": {"path": str(path), "provider": made.provider, "model": made.model,
                                                   "prompt": made.prompt}}
            run["options"] = list(options.values())
            self.store.save_run(run)
        return {"run_id": run["run_id"], "pictures": [{"option_id": i, **options[i]["picture"]} for i in ids],
                "next": "Look at each file, then rate the options."}

    def rate(self, args: RateArgs) -> dict:
        """Check and store each rating, then return the run's options ranked by score.

        Components
        ----------
        - how: How are judgments on candidates recorded and turned into a ranking?
        """
        run = self.store.get_run(args.run_id)
        known = {o["id"] for o in run["options"]}
        lo, hi = self.score_scale
        new = {}
        for r in args.ratings:
            if self.scoring == "pros_cons":
                if not isinstance(r, dict) or "option_id" not in r or not {"pros", "cons"} & set(r):
                    raise ValueError(f"each rating needs option_id and pros and/or cons, got {r!r}")
                pros, cons = [str(x) for x in r.get("pros", [])], [str(x) for x in r.get("cons", [])]
                oid, score = str(r["option_id"]), float(len(pros) - len(cons))
                rating = {"score": score, "pros": pros, "cons": cons}
            else:
                if not isinstance(r, dict) or not {"option_id", "score"} <= set(r):
                    raise ValueError(f"each rating needs option_id and score, got {r!r}")
                oid, score = str(r["option_id"]), float(r["score"])
                if not lo <= score <= hi:
                    raise ValueError(f"score {score} for {oid!r} is outside {lo}-{hi}")
                rating = {"score": score}
            if oid not in known:
                raise ValueError(f"unknown option_id {oid!r} in run {run['run_id']!r}")
            new[oid] = rating | {"rationale": str(r.get("rationale", ""))}
        run["ratings"].update(new)
        self.store.save_run(run)
        ranked = sorted((o | run["ratings"][o["id"]] for o in run["options"] if o["id"] in run["ratings"]),
                        key=lambda o: -o["score"])
        unrated = [o["id"] for o in run["options"] if o["id"] not in run["ratings"]]
        sel = next(st for st in self.steps if st.name == "select")
        extra = [f.name for f in fields(sel.args) if f.name not in ("option_id", "run_id")
                 and f.default is MISSING and f.default_factory is MISSING]
        plus = f", plus {', '.join(extra)}" if extra else ""
        nxt = (f"Select the best fit: call again with option_id={ranked[0]['id']!r} (the top score) or "
               f"another option's id{plus}.") if ranked else "Rate options first."
        if unrated:
            nxt = f"Unrated options remain ({', '.join(unrated)}); rate them too, or " + nxt[0].lower() + nxt[1:]
        return {"run_id": run["run_id"], "ranked": ranked, "unrated": unrated, "next": nxt}

    def select(self, args: SelectArgs) -> dict:
        """Look up the chosen option, apply the choice through the subclass, and store the selection.

        Components
        ----------
        - how: How is the kept candidate put to use and remembered?
        """
        run = self.store.get_run(args.run_id)
        option = next((o for o in run["options"] if o["id"] == args.option_id), None)
        if option is None:
            raise ValueError(f"unknown option_id {args.option_id!r} in run {run['run_id']!r}")
        selection = {"option_id": option["id"], **self.apply_selection(run, option, args)}
        run["selection"] = selection
        self.store.save_run(run)
        return {"run_id": run["run_id"], "selection": selection, "next": "Done: the selection is recorded."}
