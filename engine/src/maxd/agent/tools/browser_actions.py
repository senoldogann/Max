"""Save and replay named browser actions using the ordinary, gated tools."""

import asyncio
from collections.abc import Mapping
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import browser_spec
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.registry import JsonObject, JsonValue, ToolRegistry, ToolResult
from maxd.agent.tools.replay_guard import REPLAY_BATCH
from maxd.browser.replay_locator import Locator, locator_key
from maxd.browser.replay_recipe import ACTION_NAME, ReplayBatch, ReplayRecipe
from maxd.browser.replay_store import RecipeStore
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.service import BrowserService


class _Named(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=ACTION_NAME)


class _RunNamed(_Named):
    values: dict[
        Annotated[str, Field(pattern=r"^field-[0-9a-f]{16}$")],
        Annotated[str, Field(min_length=1, max_length=1000)],
    ] = Field(default_factory=dict, max_length=20)


def _arguments(
    batch: ReplayBatch,
    available: Mapping[str, Locator],
    values: Mapping[str, str],
) -> JsonObject | None:
    refs = {locator_key(target): ref for ref, target in available.items()}
    encoded: list[JsonValue] = []
    for step in batch.steps:
        ref = refs.get(step.target)
        if ref is None:
            return None
        wire: JsonObject = {"action": step.action, "ref": ref}
        if step.parameter is not None:
            wire["text"] = values[step.parameter]
        encoded.append(wire)
    return {"steps": encoded}


class BrowserActionTools:
    def __init__(
        self,
        browser: BrowserService,
        gate: Gate,
        browser_tools: ToolRegistry,
        trail: ReplayTrail,
        store: RecipeStore,
    ) -> None:
        self.runner = ReplayRunner(browser, browser_tools)
        self.gate = gate
        self.trail = trail
        self.store = store

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    browser_spec(
                        "browser_action_save",
                        "Save this chat's last supported browser sequence under a short name only "
                        "when the owner requests it. It does not keep typed values or credentials, "
                        "human verification, uploads, or unsupported steps.",
                        _Named,
                    ),
                    self.save,
                ),
                (
                    browser_spec(
                        "browser_action_run",
                        "Replay a named browser action only when the owner requests it. "
                        "Use only owner-authorized values. Never supply secrets. "
                        "Every step uses current permissions. If replay stops, read the page and "
                        "check what already happened; never repeat a submitted step blindly.",
                        _RunNamed,
                    ),
                    self.run,
                ),
            )
        )

    async def save(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            name = _Named.model_validate(arguments).name
        except ValidationError:
            return ToolResult("Give the browser action a short name without spaces.", True)
        if run.schedule_id is not None or run.conversation_id is None:
            return ToolResult("Named browser actions are saved in an owner chat.", True)
        entry = self.trail.latest(run.conversation_id)
        recipe = entry.recipe() if entry is not None else None
        if recipe is None:
            return ToolResult("No supported completed browser sequence is available to save.", True)
        url = recipe.batches[0].before.url
        decision = await self.gate.check(run, "browser_action_save", ToolTarget(url, "save"))
        if denied := decision.refusal("Max did not allow saving this browser action."):
            return ToolResult(denied, True)
        if self.trail.latest(run.conversation_id) is not entry:
            return ToolResult("The browser sequence changed; nothing was saved.", True)
        try:
            created = await asyncio.to_thread(self.store.create, name, recipe)
        except (OSError, ValueError):
            return ToolResult("Max could not store this browser action.", True)
        if not created:
            return ToolResult("A browser action with that name already exists.", True)
        fields = ", ".join(step.parameter or "" for step in recipe.inputs())
        note = f" Supply these fields on replay: {fields}." if fields else ""
        return ToolResult(f"Saved browser action: {name}.{note}", False)

    async def run(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = _RunNamed.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give the saved browser action's name.", True)
        try:
            recipe = await asyncio.to_thread(self.store.load, request.name)
        except (OSError, ValueError):
            return ToolResult("Max could not read this saved browser action.", True)
        if recipe is None:
            return ToolResult("There is no saved browser action with that name.", True)
        return await self.runner.replay(run, recipe, request.values)


class ReplayRunner:
    """The same recipe path serves named actions and scheduled replay."""

    def __init__(self, browser: BrowserService, browser_tools: ToolRegistry) -> None:
        self.browser = browser
        self.browser_tools = browser_tools
        self._running: set[str] = set()

    async def replay(
        self,
        run: RunContext,
        recipe: ReplayRecipe,
        values: Mapping[str, str],
    ) -> ToolResult:
        if run.run_id in self._running:
            return ToolResult("A browser action is already replaying for this run.", True)
        self._running.add(run.run_id)
        try:
            return await self._replay(run, recipe, values)
        finally:
            self._running.discard(run.run_id)

    async def _replay(
        self,
        run: RunContext,
        recipe: ReplayRecipe,
        values: Mapping[str, str],
    ) -> ToolResult:
        expected = {step.parameter for step in recipe.inputs()}
        if set(values) != expected:
            return ToolResult("Provide exactly the named fields before replay can start.", True)
        view = self.browser.view(run.run_id)
        start = recipe.batches[0].before.url
        releases = self.browser.owner_control.get(run.run_id).releases
        opened = await self.browser_tools.call(run, "browser_navigate", {"url": start})
        if opened.is_error or view.issued_url() != start:
            return ToolResult("Replay could not reach its starting page.\n" + opened.text, True)
        latest = ToolResult("", False)
        for index, batch in enumerate(recipe.batches):
            latest = await self._batch(run, batch, values, releases)
            if latest.is_error:
                return ToolResult(
                    f"Replay stopped in batch {index + 1}; {index} earlier batches completed. "
                    "The current batch may have partially run; do not start over blindly.\n"
                    + latest.text,
                    True,
                )
        return ToolResult(f"Replay finished {len(recipe.batches)} batches.\n" + latest.text, False)

    async def _batch(
        self,
        run: RunContext,
        batch: ReplayBatch,
        values: Mapping[str, str],
        releases: int,
    ) -> ToolResult:
        result = ToolResult("", False)
        for index, step in enumerate(batch.steps):
            # One fresh resolve per step. A completed step may have replaced
            # the next control even when the page address did not change.
            after = batch.after if index == len(batch.steps) - 1 else batch.before
            result = await self._step(
                run, ReplayBatch(before=batch.before, after=after, steps=(step,)), values, releases
            )
            if result.is_error:
                return result
        return result

    async def _step(
        self,
        run: RunContext,
        batch: ReplayBatch,
        values: Mapping[str, str],
        releases: int,
    ) -> ToolResult:
        # Keep the owner-control guard and its fresh-view stamp on both calls.
        page = await self.browser_tools.call(run, "browser_look", {})
        view = self.browser.view(run.run_id)
        control = self.browser.owner_control.get(run.run_id)
        if control.owners or control.releases != releases:
            return ToolResult("Replay stopped after a control handoff.\n" + page.text, True)
        if page.is_error or view.issued_url() != batch.before.url:
            return ToolResult("The recorded page no longer matches.\n" + page.text, True)
        arguments = _arguments(batch, view.replay_refs(), values)
        if arguments is None:
            return ToolResult("A recorded control is missing or ambiguous.\n" + page.text, True)
        token = REPLAY_BATCH.set(batch)
        try:
            acted = await self.browser_tools.call(run, "browser_act", arguments)
        finally:
            REPLAY_BATCH.reset(token)
        if acted.is_error:
            return ToolResult(acted.text + "\nLast observed page:\n" + page.text, True)
        if not view.replay_completed_act or view.issued_url() != batch.after.url:
            return ToolResult("The browser step did not finish as recorded.\n" + acted.text, True)
        return acted
