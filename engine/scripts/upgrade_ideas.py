"""Seeding ideas for the upgrade test (task 364 round 4).

Split from upgrade_data.py so each file stays under the line limit.
Standard library only (see upgrade_client.py).
"""

import json
import time

from upgrade_client import TIMEOUT_SECONDS, ApiError, Client
from upgrade_json import Json, JsonObject, objects, optional_text, text

#: The schedule idea's cron: not 30 8 * * *, the morning summary
#: starter's slot, which the new engine may add on its own.
SEEDED_SCHEDULE_CRON = "15 18 * * 5"
# The ideas one manual refresh seeds on OLD: the batch minimum is
# three, far under the 20-idea cap the new engine's starter could
# push a seeded idea past.
SEEDED_IDEAS: list[JsonObject] = [
    {
        "title": "Seed chat idea one",
        "why": "Seed why one.",
        "kind": "chat",
        "prompt": "Seed chat prompt one.",
    },
    {
        "title": "Seed chat idea two",
        "why": "Seed why two.",
        "kind": "chat",
        "prompt": "Seed chat prompt two.",
    },
    {
        "title": "Seed schedule idea",
        "why": "Seed why three.",
        "kind": "schedule",
        "prompt": "Seed schedule prompt.",
        "cron": SEEDED_SCHEDULE_CRON,
    },
]


def ideas_turn() -> list[Json]:
    """The scripted-provider turn the manual refresh consumes: the
    seeded ideas as the JSON array the generation job parses."""
    return [{"type": "text", "text": json.dumps(SEEDED_IDEAS)}]


def seed_ideas(client: Client) -> None:
    """Seed SEEDED_IDEAS with one manual refresh on OLD's scripted start.

    Run before goals and memory are seeded: until then the daily ideas
    job has nothing to suggest and never takes the day, at any hour,
    and the manual refresh reserves today (both engines record the
    attempt on a manual refresh too), so neither OLD's second start
    nor NEW runs the daily job and the verdict cannot depend on the
    clock or the zone. The refresh's own conversation is seeded data
    like any other and is compared too.
    """
    client.post("/v1/ideas/refresh", {})
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while True:
        ideas = objects(client.get("/v1/ideas"))
        if len(ideas) == len(SEEDED_IDEAS):
            kinds = sorted(text(idea, "kind") for idea in ideas)
            crons = [
                optional_text(idea, "cron") for idea in ideas if idea.get("kind") == "schedule"
            ]
            if kinds == ["chat", "chat", "schedule"] and crons == [SEEDED_SCHEDULE_CRON]:
                return
            raise ApiError(f"seeded ideas came back as {ideas!r}")
        if time.monotonic() >= deadline:
            raise ApiError(f"the ideas refresh seeded {len(ideas)} ideas, not {len(SEEDED_IDEAS)}")
        time.sleep(0.1)
