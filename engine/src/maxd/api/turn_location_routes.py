"""The location opt-in routes (task 460), behind the ``turn_location`` feature."""

from pathlib import Path

from fastapi import APIRouter

from maxd.turn_location import (
    TurnLocationSetting,
    read_turn_location_setting,
    write_turn_location_setting,
)


def register_turn_location_route(protected: APIRouter, database_path: Path) -> None:
    """Either app reads and writes the opt-in, so the Mac controls what the iPhone attaches.

    The engine stores it, and no row yet reads as off.
    """

    @protected.get("/v1/turn-location")
    def get_turn_location() -> TurnLocationSetting:
        return read_turn_location_setting(database_path)

    @protected.put("/v1/turn-location")
    def set_turn_location(body: TurnLocationSetting) -> TurnLocationSetting:
        return write_turn_location_setting(database_path, body.enabled)
