"""Convert completed ordinary browser actions into a replay trail."""

import re
from collections.abc import Sequence

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.targets import classifier_target
from maxd.browser.driver import Step
from maxd.browser.replay_locator import locator_key
from maxd.browser.replay_recipe import ReplayAddress, ReplayBatch, ReplayStep
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.view import BrowserView

_EXCLUDED = re.compile(
    r"password|passcode|protected-type=|sign[ -]?up|create account|register|captcha|"
    r"verification code|one.time|otp|credit card|card number|cc-|cvv|cvc",
    re.IGNORECASE,
)


def replayable(target: ToolTarget) -> bool:
    risk = classifier_target("browser_act", target)
    if classify(risk).category not in {RiskCategory.NONE, RiskCategory.SEND}:
        return False
    if _EXCLUDED.search(risk.element_name):
        return False
    return not any(
        field.field_type in {"password", "file"}
        or _EXCLUDED.search(f"{field.name} {field.autocomplete}")
        for field in risk.form_fields
    )


def goal_span(text: str, goal: str) -> tuple[int, int] | None:
    if not 3 <= len(text) <= 1000 or text.strip() != text or not text.isprintable():
        return None
    index = goal.find(text)
    if index < 0 or goal.find(text, index + 1) >= 0:
        return None
    end = index + len(text)
    if (index > 0 and goal[index - 1].isalnum()) or (end < len(goal) and goal[end].isalnum()):
        return None
    return index, end


def capture(
    run: RunContext, view: BrowserView, steps: Sequence[Step], targets: Sequence[ToolTarget]
) -> tuple[ReplayAddress, tuple[ReplayStep, ...]] | None:
    address = ReplayAddress.from_url(view.issued_url())
    if address is None:
        return None
    refs = view.replay_refs()
    converted: list[ReplayStep] = []
    for step, target in zip(steps, targets, strict=True):
        action = step.action
        if action != "click" and action != "scroll" and action != "type":
            return None
        if step.ref is None or not replayable(target):
            return None
        locator = refs.get(step.ref)
        if locator is None:
            return None
        span = None
        if action == "type":
            if locator.role not in {"textbox", "searchbox"} or not step.text:
                return None
            if run.schedule_id is not None and (
                run.schedule_goal is None
                or (span := goal_span(step.text, run.schedule_goal)) is None
            ):
                return None
        converted.append(ReplayStep(action=action, target=locator_key(locator), goal_span=span))
    return address, tuple(converted)


def keep_capture(
    trail: ReplayTrail,
    run: RunContext,
    view: BrowserView,
    recorded: tuple[ReplayAddress, tuple[ReplayStep, ...]] | None,
) -> None:
    key = run.conversation_id
    if key is None:
        return
    after = ReplayAddress.from_url(view.issued_url())
    if (
        recorded is None
        or not view.replay_completed_act
        or after is None
        or after.origin != recorded[0].origin
    ):
        trail.invalidate(key, run.run_id)
        return
    trail.remember(key, run.run_id, ReplayBatch(before=recorded[0], after=after, steps=recorded[1]))
