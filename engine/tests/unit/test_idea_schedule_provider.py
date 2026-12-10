"""Accepting a schedule idea maps the engine provider (task 91)."""

import pytest

from maxd.api.ideas import UnsupportedScheduleProviderError, schedule_provider
from maxd.schedules.models import ProviderName as ScheduleProviderName
from maxd.settings import ProviderName as EngineProviderName


@pytest.mark.parametrize(
    ("engine", "schedule"),
    [("claude-subscription", "claude-subscription"), ("opencode-go", "opencode-go")],
)
def test_real_providers_map_to_themselves(
    engine: EngineProviderName, schedule: ScheduleProviderName
) -> None:
    assert schedule_provider(engine) == schedule


def test_scripted_provider_cannot_run_schedules() -> None:
    with pytest.raises(UnsupportedScheduleProviderError, match="scripted"):
        schedule_provider("scripted")
