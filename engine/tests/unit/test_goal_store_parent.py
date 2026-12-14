from pathlib import Path

from maxd.schedules.models import GoalSpec
from maxd.store import initialize_database
from maxd.store.goals import GoalStore


def test_create_keeps_the_parent_named_in_the_spec(tmp_path: Path) -> None:
    """Found in the #378 migration review: ``GoalStore.create(GoalSpec(parent_id=...))``
    stored ``parent_id`` as NULL, because a keyword default overwrote the spec's value;
    only the HTTP route escaped it by passing the parent a second time."""
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    store = GoalStore(db)
    parent = store.create(GoalSpec(title="Move", category="Home", parent_id=None))

    child = store.create(GoalSpec(title="Pack", category="Home", parent_id=parent.id))

    assert child.parent_id == parent.id
    assert store.get(child.id) == child
