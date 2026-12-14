"""Bounded browser replay records without browser refs, input values or selectors."""

import re
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_NAME_CHARS = 48
MAX_BATCHES = 20
MAX_RECORD_BYTES = 192_000
ACTION_NAME = r"^[a-z0-9][a-z0-9_-]{0,47}$"
_HOST = re.compile(r"[a-z0-9][a-z0-9.:-]*", re.ASCII)
_PATH = re.compile(r"/(?:[A-Za-z0-9_~./-]*)", re.ASCII)


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _parts(url: str) -> tuple[str, str] | None:
    if "?" in url or "#" in url or len(url) > 1024:
        return None
    try:
        split = urlsplit(url)
        port = split.port
    except ValueError:
        return None
    host = split.hostname
    if (
        split.scheme not in {"http", "https"}
        or not host
        or not _HOST.fullmatch(host)
        or split.username is not None
        or split.password is not None
    ):
        return None
    path = split.path or "/"
    if (
        not _PATH.fullmatch(path)
        or "//" in path
        or any(part in {".", ".."} for part in path.split("/"))
    ):
        return None
    authority = f"[{host}]" if ":" in host else host
    if port is not None and port != (443 if split.scheme == "https" else 80):
        authority += f":{port}"
    origin = f"{split.scheme}://{authority}"
    if url not in (origin + path, origin if path == "/" else ""):
        return None
    return origin, path


class ReplayAddress(_Record):
    origin: str
    path: str

    @model_validator(mode="after")
    def address_is_canonical(self) -> Self:
        if _parts(self.url) != (self.origin, self.path):
            raise ValueError("browser replay needs a plain canonical address")
        return self

    @property
    def url(self) -> str:
        return self.origin + self.path

    @classmethod
    def from_url(cls, url: str) -> Self | None:
        parts = _parts(url)
        return cls(origin=parts[0], path=parts[1]) if parts else None


class ReplayStep(_Record):
    action: Literal["click", "scroll", "type"]
    target: str = Field(pattern=r"^[0-9a-f]{64}$")
    goal_span: tuple[int, int] | None = None

    @property
    def parameter(self) -> str | None:
        if self.action != "type":
            return None
        return "field-" + self.target[:16]

    @model_validator(mode="after")
    def binding_is_bounded(self) -> Self:
        if self.goal_span is not None:
            start, end = self.goal_span
            if self.action != "type" or not 0 <= start < end <= 32_768 or end - start > 1000:
                raise ValueError("invalid replay field binding")
        return self


class ReplayBatch(_Record):
    before: ReplayAddress
    after: ReplayAddress
    steps: tuple[ReplayStep, ...] = Field(min_length=1, max_length=10)


class ReplayRecipe(_Record):
    batches: tuple[ReplayBatch, ...] = Field(min_length=1, max_length=MAX_BATCHES)

    def inputs(self) -> tuple[ReplayStep, ...]:
        return tuple(
            step for batch in self.batches for step in batch.steps if step.action == "type"
        )

    def from_goal(self, goal: str) -> dict[str, str] | None:
        values: dict[str, str] = {}
        for step in self.inputs():
            key, span = step.parameter, step.goal_span
            if key is None or span is None or span[1] > len(goal):
                return None
            values[key] = goal[span[0] : span[1]]
        return values

    @model_validator(mode="after")
    def one_continuous_origin(self) -> Self:
        params = [step.parameter for step in self.inputs()]
        if len(set(params)) != len(params):
            raise ValueError("the same input cannot be written twice in a recipe")
        expect = self.batches[0].before
        for batch in self.batches:
            if batch.before != expect or batch.before.origin != batch.after.origin:
                raise ValueError("browser replay requires a continuous sequence on one origin")
            expect = batch.after
        return self
