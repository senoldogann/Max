"""The 503 answers for a run the launcher refused to start.

Shutdown keeps its plain "engine is stopping"; the owner's erase answers
with its own code, so a client can tell the owner why (recheck-386-r2).
"""

from fastapi import HTTPException

from maxd.engine_closing import EngineClosing, EngineErasing

#: The code a refused request carries while the owner's erase runs.
ERASE_IN_PROGRESS = "erase_in_progress"
ERASING_MESSAGE = "Max is erasing its data. Try again when the erase has finished."


def erasing_refusal() -> HTTPException:
    return HTTPException(
        status_code=503, detail={"code": ERASE_IN_PROGRESS, "error": ERASING_MESSAGE}
    )


def not_started(error: EngineClosing) -> HTTPException:
    """The answer for a refused start: the erase's code, or the shutdown's words."""
    if isinstance(error, EngineErasing):
        return erasing_refusal()
    return HTTPException(status_code=503, detail="engine is stopping")
