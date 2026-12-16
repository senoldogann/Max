"""Device-only routes for the owner-reviewed skill pilot."""

from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import UUID4, BaseModel, ConfigDict, Field

from maxd.api.not_started import erasing_refusal
from maxd.api.responses import ChatRunState, CreatedRun
from maxd.api.run_launch import EngineClosing, RunLauncher
from maxd.engine_closing import EngineErasing
from maxd.store.chat_queue import MessageIDConflict, SkillInvocation, admit_chat_message
from maxd.store.runs import RunStore
from maxd.store.skills import Proposal, Skill, SkillError, SkillStore


class SkillSummary(BaseModel):
    id: str
    slug: str
    revision: int
    title: str | None


class SkillDetails(SkillSummary):
    instructions: str | None


class ProposalDetails(BaseModel):
    id: str
    digest: str
    slug: str | None
    title: str | None
    instructions: str | None
    status: str
    skill_id: str | None


class DecideProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["approve", "decline"]


class EditSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=80)
    instructions: str = Field(min_length=1, max_length=4096)


class InvokeSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skill_id: UUID4
    revision: int = Field(ge=1)
    text: str = Field(default="", max_length=92_000)


def _problem(error: SkillError) -> HTTPException:
    statuses = {"skill_invalid": 422, "skill_unavailable": 404, "skill_proposal_unavailable": 404}
    return HTTPException(statuses.get(error.code, 409), detail={"code": error.code})


def _proposal(proposal: Proposal) -> ProposalDetails:
    return ProposalDetails.model_validate(asdict(proposal))


def _skill(skill: Skill) -> SkillDetails:
    return SkillDetails.model_validate(asdict(skill))


def _register_catalog(router: APIRouter, store: SkillStore) -> None:
    @router.get("/v1/skills")
    def catalog() -> list[SkillSummary]:
        return [SkillSummary.model_validate(asdict(skill)) for skill in store.catalog()]

    @router.get("/v1/skills/{skill_id}")
    def detail(skill_id: UUID4) -> SkillDetails:
        skill = store.get(skill_id.hex)
        if skill is None:
            raise HTTPException(404, detail={"code": "skill_unavailable"})
        return _skill(skill)

    @router.patch("/v1/skills/{skill_id}")
    def edit(skill_id: UUID4, body: EditSkill) -> SkillDetails:
        try:
            return _skill(store.edit(skill_id.hex, body.revision, body.title, body.instructions))
        except SkillError as error:
            raise _problem(error) from None

    @router.delete("/v1/skills/{skill_id}", status_code=204)
    def delete(skill_id: UUID4, revision: int) -> Response:
        try:
            store.delete(skill_id.hex, revision)
        except SkillError as error:
            raise _problem(error) from None
        return Response(status_code=204)


def _register_proposals(router: APIRouter, store: SkillStore) -> None:
    @router.get("/v1/skill-proposals/{proposal_id}")
    def read(proposal_id: UUID4) -> ProposalDetails:
        proposal = store.proposal(proposal_id.hex)
        if proposal is None:
            raise HTTPException(404, detail={"code": "skill_proposal_unavailable"})
        return _proposal(proposal)

    @router.put("/v1/skill-proposals/{proposal_id}/decision")
    def decide(proposal_id: UUID4, body: DecideProposal) -> ProposalDetails:
        try:
            return _proposal(store.decide(proposal_id.hex, body.digest, body.decision))
        except SkillError as error:
            raise _problem(error) from None


def register_skills(router: APIRouter, launcher: RunLauncher) -> None:
    path = launcher.settings.database_path
    store = SkillStore(path)
    _register_catalog(router, store)
    _register_proposals(router, store)

    @router.put(
        "/v1/conversations/{conversation_id}/skill-invocations/{message_id}", status_code=201
    )
    async def invoke(conversation_id: str, message_id: UUID4, body: InvokeSkill) -> CreatedRun:
        try:
            run_id = await launcher.submit_message(
                conversation_id,
                lambda: admit_chat_message(
                    path,
                    conversation_id,
                    body.text,
                    launcher.settings.provider,
                    message_id.hex,
                    skill=SkillInvocation(body.skill_id.hex, body.revision),
                ),
                release_replay=False,
            )
        except EngineErasing:
            raise erasing_refusal() from None
        except EngineClosing:
            raise HTTPException(503, detail={"code": "engine_stopping"}) from None
        except MessageIDConflict:
            raise HTTPException(409, detail={"code": "message_id_conflict"}) from None
        except SkillError as error:
            raise _problem(error) from None
        if run_id is None:
            raise HTTPException(404, detail={"code": "conversation_not_found"})
        run = RunStore(path).get_run(run_id)
        state: ChatRunState | None = None
        if run is not None and run.status in ("queued", "running", "done", "error"):
            state = run.status
        return CreatedRun(run_id=run_id, run_state=state)
