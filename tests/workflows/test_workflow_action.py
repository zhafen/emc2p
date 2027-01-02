"""Tests for WorkflowAction's dispatch: no arguments describe, a step's arguments run that step, others explain.

Components
----------
- how: How is routing one repeated call to the right stage checked?
- how_parent: tests.workflows.__init__
"""

from dataclasses import dataclass

from emc2p.workflows import Step, WorkflowAction, arg


@dataclass(kw_only=True)
class StartArgs:
    size: int = arg("How big.", 2)


@dataclass(kw_only=True)
class FinishArgs:
    token: str = arg("The token start returned.")
    note: str | None = arg("Optional note.", None)


@dataclass(kw_only=True)
class ClashArgs:
    token: str = arg("Same required name as finish.")


class Toy(WorkflowAction):
    name = "toy"
    purpose = "A two-step toy."
    steps = (
        Step("start", "Begin.", StartArgs, "start", "token"),
        Step("finish", "End.", FinishArgs, "finish", "done"),
    )

    def start(self, args):
        return {"token": "t" * args.size, "next": "call finish"}

    def finish(self, args):
        if args.token == "bad":
            raise ValueError("bad token")
        return {"done": args.token, "note": args.note, "next": "done"}


def test_no_arguments_describe_every_step_and_its_arguments():
    d = Toy()()
    assert d["workflow"] == "toy" and d["start_with"] == "start"
    assert [s["name"] for s in d["steps"]] == ["start", "finish"]
    finish = d["steps"][1]["arguments"]
    assert finish[0] == {"name": "token", "type": "str", "required": True, "meaning": "The token start returned."}
    assert finish[1]["required"] is False and finish[1]["default"] is None
    assert "finish(token: str, note: str | None = None)" in d["instructions"]


def test_step_arguments_run_that_step():
    toy = Toy()
    assert toy(size=3) == {"workflow": "toy", "step": "start", "token": "ttt", "next": "call finish"}
    out = toy(token="ttt", note="hi")
    assert out["step"] == "finish" and out["done"] == "ttt" and out["note"] == "hi"


def test_scalar_arguments_are_coerced_to_declared_types():
    assert Toy()(size="2")["token"] == "tt"


def test_unknown_arguments_return_error_with_description():
    out = Toy()(bogus=1)
    assert "matches no step" in out["error"]
    assert out["description"]["steps"][0]["name"] == "start"


def test_mixing_two_steps_arguments_matches_none():
    assert "matches no step" in Toy()(size=1, token="x")["error"]


def test_ambiguous_arguments_name_the_candidate_steps():
    class Clash(Toy):
        steps = Toy.steps + (Step("clash", "Also takes token.", ClashArgs, "finish"),)

    out = Clash()(token="x")
    assert "more than one step (finish, clash)" in out["error"]
    assert "instructions" in out["description"]


def test_step_failure_returns_error_naming_the_step():
    out = Toy()(token="bad")
    assert out["step"] == "finish" and "bad token" in out["error"] and "description" in out


def test_with_args_swaps_arguments_but_keeps_handler():
    s = Toy.steps[1].with_args(ClashArgs, summary="Narrower.")
    assert s.handler == "finish" and s.summary == "Narrower." and s.required() == {"token"}
    assert not s.accepts({"token", "note"})
