"""Workflow actions: one entry point an agent calls repeatedly, stepping through a fixed workflow.

An action pairs part of a domain model (well-defined steps over data) with
just-in-time (JIT) instructions: the agent learns what to do at the moment
it needs to, from the action's own replies, instead of from a prompt
written up front. Calling an action with no arguments describes its
workflow; calling it with one step's arguments runs that step and says
what to do next. Every reply is a plain JSON-serializable dict, so the same
action can later back an MCP tool unchanged.

Components
----------
- how: How does an agent learn what each stage accepts and run the stages through a single call?
- how_parent: emc2p.workflows.__init__
"""

from __future__ import annotations

import dataclasses
import typing
from dataclasses import MISSING, dataclass, field
from typing import Any, ClassVar


def arg(doc: str, default: Any = MISSING, *, default_factory: Any = MISSING) -> Any:
    """Declare one step argument: a dataclass field whose ``doc`` tells the agent what it means.

    Components
    ----------
    - how: How is what an accepted value means written next to the value's type?
    """
    if default_factory is not MISSING:
        return field(default_factory=default_factory, metadata={"doc": doc})
    return field(default=default, metadata={"doc": doc})


@dataclass(frozen=True)
class Step:
    """One step of a workflow: a name, what the step does, its argument dataclass and the method run.

    ``args`` is a dataclass (declare fields with `arg`): fields without a
    default are required, the rest optional. ``handler`` names the method
    of the action that runs the step, so a subclass can override the method
    or swap ``args`` (`with_args`) without touching dispatch.

    Components
    ----------
    - how: How is a single stage declared, so that a subclass can reuse or replace the stage?
    """

    name: str
    summary: str
    args: type
    handler: str
    returns: str = ""

    def with_args(self, args: type, **changes: Any) -> Step:
        """Return a copy of this step taking ``args`` instead (plus any other field ``changes``).

        Components
        ----------
        - how: How does a subclass widen or narrow what a reused stage accepts?
        """
        return dataclasses.replace(self, args=args, **changes)

    def fields(self) -> list[dataclasses.Field]:
        """The argument fields, in declaration order.

        Components
        ----------
        - how: How are the accepted names listed?
        """
        return list(dataclasses.fields(self.args))

    def required(self) -> set[str]:
        """Names of the arguments that have no default.

        Components
        ----------
        - how: How is a call told apart from calls to other stages?
        """
        return {f.name for f in self.fields() if f.default is MISSING and f.default_factory is MISSING}

    def accepts(self, given: set[str]) -> bool:
        """True if every given name is an argument here and every required argument is given.

        Components
        ----------
        - how: How is a call matched to the stage the call was meant for?
        """
        return given <= {f.name for f in self.fields()} and self.required() <= given

    def describe(self) -> dict:
        """This step as a dict: name, summary, returns and each argument's name, type, default and meaning.

        Components
        ----------
        - how: How does an agent see what a stage needs before calling the stage?
        """
        hints = typing.get_type_hints(self.args)
        arguments = []
        for f in self.fields():
            a = {"name": f.name, "type": _type_name(hints.get(f.name, Any)),
                 "required": f.name in self.required(), "meaning": f.metadata.get("doc", "")}
            if f.default is not MISSING:
                a["default"] = f.default
            arguments.append(a)
        return {"name": self.name, "summary": self.summary, "arguments": arguments, "returns": self.returns}


def _type_name(t: Any) -> str:
    """A short readable name for a type hint (``int``, ``int | None``, ``list[dict]``).

    Components
    ----------
    - how: How is a type hint shown in plain words?
    - how_parent: Step.describe
    """
    if isinstance(t, type) and not typing.get_args(t):
        return t.__name__
    return str(t).replace("typing.", "").replace("NoneType", "None")


def _coerce(value: Any, hint: Any) -> Any:
    """Convert ``value`` to ``hint`` where that is an unambiguous scalar conversion; else return it as is.

    Components
    ----------
    - how: How do loosely typed values from an agent become the declared types?
    - how_parent: WorkflowAction.__call__
    """
    options = [a for a in typing.get_args(hint) if a is not type(None)] if typing.get_args(hint) else [hint]
    if value is None or len(options) != 1 or options[0] not in (int, float, str):
        return value
    target = options[0]
    if target is int and isinstance(value, float) and not value.is_integer():
        raise ValueError(f"expected a whole number, got {value!r}")
    return target(value)


class WorkflowAction:
    """An action an agent drives by calling the action repeatedly; the arguments given pick the step.

    Subclasses set ``name``, ``purpose`` and ``steps`` (an ordered tuple of
    `Step`) and implement each step's ``handler`` method, which takes the
    step's argument dataclass and returns a JSON-serializable dict
    (including a ``next`` instruction). Dispatch lives only here.

    Components
    ----------
    - how: How does a single entry point carry a whole multi-stage task, from first briefing to the last stage?
    """

    name: ClassVar[str] = "workflow"
    purpose: ClassVar[str] = ""
    steps: ClassVar[tuple[Step, ...]] = ()

    def __call__(self, **kwargs: Any) -> dict:
        """Describe the workflow (no arguments) or run the one step whose arguments were given.

        A call matching no step, or more than one, returns an ``error`` dict
        carrying the full description so the agent can retry correctly.

        Components
        ----------
        - how: How is a call routed to the right stage, with a recoverable reply on a mismatch?
        """
        if not kwargs:
            return self.describe()
        given = set(kwargs)
        matches = [s for s in self.steps if s.accepts(given)]
        if len(matches) != 1:
            problem = "matches no step" if not matches else (
                "matches more than one step (" + ", ".join(s.name for s in matches) + ")")
            return self.error(f"Arguments {sorted(given)} {problem}.")
        step = matches[0]
        try:
            hints = typing.get_type_hints(step.args)
            args = step.args(**{k: _coerce(v, hints.get(k, Any)) for k, v in kwargs.items()})
            result = getattr(self, step.handler)(args)
        except (TypeError, ValueError, KeyError) as e:
            return self.error(f"Step {step.name!r} failed: {e}", step=step.name)
        return {"workflow": self.name, "step": step.name, **result}

    def describe(self) -> dict:
        """The workflow as JIT instructions: purpose, each step's arguments, and which step comes first.

        Components
        ----------
        - how: How does an agent with no prior briefing find out what to do?
        """
        steps = [s.describe() for s in self.steps]
        first = self.steps[0].name if self.steps else None
        return {"workflow": self.name, "purpose": self.purpose, "steps": steps, "start_with": first,
                "instructions": self.instructions()}

    def instructions(self) -> str:
        """The description as one block of text: how to call, then each step and its arguments.

        Components
        ----------
        - how: How is a stage list turned into prose an agent can follow?
        """
        lines = [f"{self.name}: {self.purpose}".rstrip(": "),
                 "Call with one step's arguments to run that step; with no arguments to see this again.",
                 "Steps, in order:"]
        for i, s in enumerate(self.steps, 1):
            d = s.describe()
            args = ", ".join(
                f"{a['name']}: {a['type']}" + ("" if a["required"] else f" = {a.get('default')!r}")
                for a in d["arguments"])
            lines.append(f"{i}. {s.name}({args}) -- {s.summary}")
            lines.extend(f"     {a['name']}: {a['meaning']}" for a in d["arguments"] if a["meaning"])
            if s.returns:
                lines.append(f"     returns: {s.returns}")
        if self.steps:
            lines.append(f"Start with {self.steps[0].name}.")
        return "\n".join(lines)

    def error(self, message: str, step: str | None = None) -> dict:
        """An error reply: the message plus the full workflow description to recover from.

        Components
        ----------
        - how: How does a wrong call still leave an agent knowing how to proceed?
        """
        out = {"workflow": self.name, "error": message}
        if step:
            out["step"] = step
        out["description"] = self.describe()
        return out
