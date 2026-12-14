"""Choice questions: the ``ask_owner`` tool (docs/rich-replies.md, v1.3)."""

from secrets import token_hex
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.rich_items import (
    MAX_OPTION_DESCRIPTION,
    MAX_OPTION_LABEL,
    MAX_OPTIONS,
    MAX_QUESTION,
    QuestionItem,
    QuestionOption,
    question_item,
)

DESCRIPTION = (
    "Ask the owner one question with 2 to 4 numbered answers, so they answer with one tap. "
    "Ask only when the answers lead to different work; a question whose answers all lead to "
    "the same next step only costs the owner a tap. The question ends the reply: call it last "
    "and write no text after it."
)


class _OptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=1, pattern=r"^[1-4]$")
    label: str = Field(min_length=1, max_length=MAX_OPTION_LABEL)
    description: str = Field(default="", max_length=MAX_OPTION_DESCRIPTION)


class _AskOwner(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    options: list[_OptionIn] = Field(min_length=2, max_length=MAX_OPTIONS)


def _ask_spec() -> ToolSpec:
    return ToolSpec("ask_owner", DESCRIPTION, cast(JsonObject, _AskOwner.model_json_schema()))


class AskOwner:
    """The typed tool that asks the owner to pick one answer."""

    def registry(self) -> ToolRegistry:
        return ToolRegistry(((_ask_spec(), self.call),))

    async def call(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        if run.approval_mode == "full_auto" and run.schedule_id is None:
            return ToolResult(
                "This chat runs without clarifying questions. Take the safe part, "
                "state any assumption, and keep every required approval.",
                True,
            )
        try:
            payload = _AskOwner.model_validate(arguments)
        except ValidationError:
            return ToolResult("A question needs a sentence and 2 to 4 numbered options.", True)
        numbers = [option.id for option in payload.options]
        if len(set(numbers)) != len(numbers):
            return ToolResult("Each option needs its own number, 1 to 4.", True)
        if any(isinstance(item, QuestionItem) for item in run.activity.items()):
            return ToolResult("A reply holds one question.", True)
        options = [
            QuestionOption(id=option.id, label=option.label, description=option.description)
            for option in payload.options
        ]
        run.activity.add(question_item(f"call_{token_hex(8)}", payload.question, options))
        # The run ends here. The engine stops reading the provider stream after
        # this tool's result, so prose after the question never reaches the
        # reply and the choices are not buried.
        run.activity.end_turn()
        return ToolResult("question presented; end the reply", False)
