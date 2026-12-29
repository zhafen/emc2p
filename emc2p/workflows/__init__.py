"""Agentic workflows: a domain model's well-defined actions, told to an agent just in time.

Each action is a `WorkflowAction`: an ordered set of steps behind one entry
point the agent calls repeatedly, whose replies carry the instructions for
the next call. `CreativeProcess` is the template for creative work
(generate options at random, rate them, select one); `NameEntity` and its
`name_entity` function apply it to naming entities. `OpenAIImages` and
`GeminiImages` let a creative process draw its options, with an API key.

Components
----------
- how: How does an agent get told what to do at the moment a task needs judgment that code can't supply?
- how_parent: emc2p_agentic_workflows
"""

from emc2p.workflows.base import Step, WorkflowAction, arg
from emc2p.workflows.creative import CreativeProcess, CreativeStore, InMemoryStore
from emc2p.workflows.images import GeminiImages, ImageError, ImageMaker, OpenAIImages
from emc2p.workflows.naming import COMBINATION_RULES, NameEntity, name_entity, use_name_entity

__all__ = [
    "COMBINATION_RULES",
    "CreativeProcess",
    "CreativeStore",
    "GeminiImages",
    "ImageError",
    "ImageMaker",
    "InMemoryStore",
    "NameEntity",
    "OpenAIImages",
    "Step",
    "WorkflowAction",
    "arg",
    "name_entity",
    "use_name_entity",
]
