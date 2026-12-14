"""One capture route and the table for the dark Skills test harness."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    name: str
    method: str
    template: str
    swift_type: str
    kind: str

    pilot_only: bool = False


def _skills_route(
    name: str, method: str, template: str, swift_type: str, kind: str = "json"
) -> Route:
    return Route(name, method, template, swift_type, kind, pilot_only=True)


SKILL_ROUTES: tuple[Route, ...] = (
    _skills_route("skills-catalog", "GET", "/v1/skills", "[SkillSummary]"),
    _skills_route("skill-read", "GET", "/v1/skills/{skill_id}", "SkillDetails"),
    _skills_route("skill-edit", "PATCH", "/v1/skills/{skill_id}", "SkillDetails"),
    _skills_route("skill-delete", "DELETE", "/v1/skills/{skill_id}", "Void", "void"),
    _skills_route(
        "skill-proposal-read", "GET", "/v1/skill-proposals/{proposal_id}", "SkillProposal"
    ),
    _skills_route(
        "skill-proposal-decision",
        "PUT",
        "/v1/skill-proposals/{proposal_id}/decision",
        "SkillProposal",
    ),
    _skills_route(
        "skill-literal-message",
        "PUT",
        "/v1/conversations/{conversation_id}/literal-messages/{message_id}",
        "CreatedRun",
    ),
    _skills_route(
        "skill-invocation",
        "PUT",
        "/v1/conversations/{conversation_id}/skill-invocations/{message_id}",
        "CreatedRun",
    ),
)
