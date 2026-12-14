"""Which Claude model and effort a run asks for: settings defaults, schedule overrides.

The Claude Code CLI takes ``--model`` and ``--effort`` per process. Max passes them only when
the owner (or a schedule) chose one, so an unconfigured Max keeps using the CLI's own default.
An unavailable model is never replaced by another one: the CLI's own error fails that run.
"""

import re
from dataclasses import dataclass
from typing import Literal

type Effort = Literal["default", "low", "medium", "high"]

EFFORTS: tuple[Effort, ...] = ("default", "low", "medium", "high")
DEFAULT_EFFORT: Effort = "default"

#: A model is an alias (``sonnet``, ``opus``, ``haiku``) or a full model name.
MAX_MODEL_LENGTH = 100
_MODEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]*")


@dataclass(frozen=True, slots=True)
class ModelChoice:
    """The model and effort one run asks the CLI for.

    An empty ``model`` and the ``default`` effort mean "whatever the CLI picks", so
    Max changes a run only when the owner asked for a change.
    """

    model: str
    effort: Effort


CLI_DEFAULT = ModelChoice(model="", effort=DEFAULT_EFFORT)


def valid_model(value: str) -> bool:
    """True for a model name or alias the CLI accepts; the empty string is the default."""
    return value == "" or (
        len(value) <= MAX_MODEL_LENGTH and _MODEL_PATTERN.fullmatch(value) is not None
    )


def valid_effort(value: str) -> bool:
    """True for one of the four effort levels Max offers."""
    return value in EFFORTS


def resolve_choice(default: ModelChoice, model: str | None, effort: Effort | None) -> ModelChoice:
    """One run's choice: an override when it is set, else the settings default.

    ``None`` means the override does not name a value; an empty model and the
    ``default`` effort are overrides to the CLI's own choice.
    """
    return ModelChoice(
        model=default.model if model is None else model,
        effort=default.effort if effort is None else effort,
    )


def choice_arguments(choice: ModelChoice) -> list[str]:
    """The CLI flags for a choice; the CLI's own default adds no flag at all."""
    arguments: list[str] = []
    if choice.model:
        arguments.extend(["--model", choice.model])
    if choice.effort != DEFAULT_EFFORT:
        arguments.extend(["--effort", choice.effort])
    return arguments
