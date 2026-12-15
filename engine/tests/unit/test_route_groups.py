"""The route group registry (task 648).

``register_routes`` registers each entry of ``ROUTE_GROUPS`` in order; the
shared routers reach both surfaces exactly once, in the one group that
includes them.
"""

from maxd.api import routes


def test_the_shared_routers_are_included_once() -> None:
    assert routes.ROUTE_GROUPS.count(routes._include_routers) == 1  # pyright: ignore[reportPrivateUsage]


def test_the_registry_is_a_plain_tuple_of_groups() -> None:
    assert isinstance(routes.ROUTE_GROUPS, tuple)
    assert all(callable(group) for group in routes.ROUTE_GROUPS)
