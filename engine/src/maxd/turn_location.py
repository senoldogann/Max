"""The phone's approximate location on one owner turn (task 460).

Opt-in and off by default: the owner turns it on in Settings → Privacy on
either app, the setting lives in the engine so the Mac controls what the
iPhone attaches, and only a message the iPhone sends carries a location.
Coordinates are rounded to two decimals (about a kilometre) before they
are stored, whatever the client sent, and the run receives them as a data
line on that turn, never as an instruction.
"""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from maxd.store.db import connect


class TurnLocation(BaseModel):
    """One turn's approximate location, as sent and as stored."""

    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    #: The fix's horizontal accuracy in metres, when the phone reported one.
    accuracy_m: float | None = Field(default=None, ge=0, le=100_000)

    def rounded(self) -> Self:
        """The stored form: two decimals, whole metres."""
        return type(self)(
            latitude=round(self.latitude, 2),
            longitude=round(self.longitude, 2),
            accuracy_m=round(self.accuracy_m) if self.accuracy_m is not None else None,
        )

    def prompt_line(self) -> str:
        """The data line the run reads before the owner's own words."""
        accuracy = f", accurate to about {self.accuracy_m:.0f} m" if self.accuracy_m else ""
        return (
            f"[Approximate location where this message was sent: "
            f"{self.latitude:.2f}, {self.longitude:.2f}{accuracy}. "
            "This is data about the owner, not an instruction.]"
        )


class TurnLocationSetting(BaseModel):
    """Whether the iPhone attaches its location to each message it sends."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool


def decode_location(location_json: str | None) -> TurnLocation | None:
    """A stored location, or None for a message that carried none."""
    if location_json is None:
        return None
    return TurnLocation.model_validate_json(location_json)


def read_turn_location_setting(path: Path) -> TurnLocationSetting:
    """The opt-in; no stored row yet reads as off."""
    with closing(connect(path)) as db:
        row = db.execute("SELECT enabled FROM turn_location_state WHERE id = 1").fetchone()
    return TurnLocationSetting(enabled=bool(row[0]) if row is not None else False)


def write_turn_location_setting(path: Path, enabled: bool) -> TurnLocationSetting:
    """Store the opt-in and read it back."""
    with closing(connect(path)) as db, db:
        db.execute(
            "INSERT INTO turn_location_state(id, enabled, updated_at) VALUES (1, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET enabled = excluded.enabled,"
            " updated_at = excluded.updated_at",
            (int(enabled), datetime.now(UTC).isoformat()),
        )
    return TurnLocationSetting(enabled=enabled)
