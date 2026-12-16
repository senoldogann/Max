"""The upgrade test's pure comparisons (task 364).

Split from seed_upgrade_data.py so each file stays under the line
limit. Every problem is its own check line: a red upgrade run names
everything that changed, with no cap hiding the important one (task
364 re-check N4).
"""

from dataclasses import dataclass, replace

from upgrade_client import build_matches
from upgrade_data import POLICY_CHOICES
from upgrade_ideas import is_starter
from upgrade_json import JsonObject, optional_text
from upgrade_manifest import Manifest, row_differences, row_id
from upgrade_runs import STARTED_RUN_BACKFILL, RunHistory, backfilled_history

#: STARTER_IDEA_CRON (upgrade_ideas) names the morning summary starter
#: by its slot: stable-20261211 has no such idea and the new engine
#: offers it at start; stable-20261212 already offered it on OLD, so
#: then it is seeded data in the manifest and no new idea may appear.
STARTER_IDEA_CHECK = "new idea: the morning summary starter (offered by the new engine)"


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def report(checks: list[Check]) -> int:
    """Print one line per check; the number of failures."""
    for check in checks:
        detail = f" ({check.detail})" if check.detail and not check.ok else ""
        print(f"{'ok' if check.ok else 'FAIL'} - {check.name}{detail}")
    return sum(0 if check.ok else 1 for check in checks)


def _problem_checks(name: str, problems: list[str]) -> list[Check]:
    """One ok line, or one FAIL line per problem, uncapped."""
    if not problems:
        return [Check(name, True, "")]
    return [Check(name, False, problem) for problem in problems]


def build_check(version: JsonObject, expect_build: str) -> Check:
    """The app's build-match rule on the version reply."""
    return Check(
        "version reports the expected build",
        build_matches(version, expect_build),
        f"expected {expect_build}, got "
        f"build {optional_text(version, 'engine_build')!r} "
        f"version {optional_text(version, 'engine_version')!r}",
    )


def _rows_check(name: str, before: list[JsonObject], now: list[JsonObject]) -> list[Check]:
    problems, added_fields = row_differences(before, now)
    checks = _problem_checks(name, problems)
    checks += [
        Check(f"new field {name.split()[0]}.{added} (added by the new engine)", True, "")
        for added in added_fields
    ]
    return checks


def _ideas_checks(before: Manifest, now: Manifest) -> list[Check]:
    """Every seeded idea whole; the one idea an upgrade may add is the starter.

    An engine offers its built-in morning summary once, so that idea
    appearing after the upgrade is the product working and gets its own
    line, but only when the old engine had not offered it: a starter
    already in the manifest is the one there may be, and a new engine
    that offers another no longer knows its own idea. Any other idea
    that appears, and a second starter, stay problems.
    """
    seeded = {row_id(row) for row in before.ideas}
    seeded_starters = sum(1 for row in before.ideas if is_starter(row))
    starters = [row_id(row) for row in now.ideas if row_id(row) not in seeded and is_starter(row)]
    offered = starters[: max(0, 1 - seeded_starters)]
    compared = [row for row in now.ideas if row_id(row) not in offered]
    checks = _rows_check("ideas unchanged", before.ideas, compared)
    checks += [Check(STARTER_IDEA_CHECK, True, "") for _ in offered]
    return checks


def _messages_check(before: Manifest, now: Manifest) -> list[Check]:
    now_by_id = {str(item.row.get("id")): item for item in now.conversations}
    problems: list[str] = []
    added_fields: set[str] = set()
    for item in before.conversations:
        current = now_by_id.get(str(item.row.get("id")))
        if current is None:
            continue  # the conversations check names the lost id
        order_before = [str(row.get("id")) for row in item.messages]
        order_now = [str(row.get("id")) for row in current.messages]
        if order_before != order_now:
            problems.append(
                f"conversation {str(item.row.get('id'))[:8]}: message order or count changed "
                f"({len(order_before)} -> {len(order_now)})"
            )
        found, added = row_differences(item.messages, current.messages)
        problems += found
        added_fields |= set(added)
    checks = _problem_checks("messages unchanged", problems)
    checks += [
        Check(f"new field messages.{added} (added by the new engine)", True, "")
        for added in sorted(added_fields)
    ]
    return checks


def _policy_checks(before: Manifest, now: Manifest) -> list[Check]:
    problems: list[str] = []
    if now.policy.revision != before.policy.revision:
        problems.append(f"revision {before.policy.revision} -> {now.policy.revision}")
    if now.policy.never_ask != before.policy.never_ask:
        problems.append(f"never_ask {before.policy.never_ask} -> {now.policy.never_ask}")
    for category, choice in before.policy.choices.items():
        current = now.policy.choices.get(category)
        if current != choice:
            problems.append(f"category {category}: {choice} -> {current}")
    for category, choice in POLICY_CHOICES.items():
        if now.policy.choices.get(category) != choice:
            problems.append(f"explicit choice {category} is not {choice}")
    checks = _problem_checks("explicit Ask/Block choices unchanged", problems)
    for category in sorted(set(now.policy.choices) - set(before.policy.choices)):
        choice = now.policy.choices[category]
        checks.append(
            Check(
                f"new category {category} (inherit)",
                choice == "inherit",
                f"added with choice {choice}, not inherit",
            )
        )
    return checks


def _settings_checks(before: Manifest, now: Manifest) -> list[Check]:
    problems: list[str] = []
    if now.settings_problem != before.settings_problem:
        problems.append(
            f"settings file problem {before.settings_problem!r} -> {now.settings_problem!r}"
        )
    for key, value in before.settings_file.items():
        if now.settings_file.get(key) != value:
            problems.append(f"{key}: {value!r} -> {now.settings_file.get(key)!r}")
    return _problem_checks("settings.json values unchanged", problems)


def report_checks(
    before: Manifest,
    row: JsonObject | None,
    screenshot_sha256: str | None,
    *,
    screenshot_read: bool = True,
) -> list[Check]:
    """The stored report row and screenshot file, compared before any
    re-PUT can repair them. Row and screenshot are compared
    independently: a lost file never hides a changed row, and a column
    only the new engine stores is a new field, reported like a new API
    field, not a failure. A screenshot that could not be read
    (``screenshot_read`` False) is not compared, so no digest line is
    invented beside the read error the caller reports."""
    problems: list[str] = []
    added: list[str] = []
    if before.report_row is None:
        problems.append("the manifest holds no report row")
    elif row is None:
        problems.append("the data directory holds no report row")
    else:
        for key, value in before.report_row.items():
            if key not in row:
                problems.append(f"{key}: {value!r} -> gone")
            elif type(row[key]) is not type(value) or row[key] != value:
                problems.append(f"{key}: {value!r} -> {row[key]!r}")
        added = sorted(set(row) - set(before.report_row))
    if screenshot_read and before.report_screenshot_sha256 != screenshot_sha256:
        problems.append(
            f"screenshot sha256 {str(before.report_screenshot_sha256)[:12]} -> "
            f"{str(screenshot_sha256)[:12]}"
        )
    checks = _problem_checks("problem report row and screenshot unchanged", problems)
    checks += [
        Check(f"new field problem_reports.{key} (added by the new engine)", True, "")
        for key in added
    ]
    return checks


def run_history_checks(before: RunHistory, now: RunHistory) -> list[Check]:
    return [
        check
        for section in sorted(before.keys() | now.keys())
        for check in _rows_check(
            f"{section} unchanged", before.get(section, []), now.get(section, [])
        )
    ]


def expected_manifest(before: Manifest, applied_migrations: frozenset[str]) -> Manifest:
    """The seeded manifest as the store's applied migrations should leave it.

    Only a migration the verified store records as applied changes the
    expectation: after a rollback restores OLD's database the seeded
    rows must come back exactly as they were.
    """
    if STARTED_RUN_BACKFILL not in applied_migrations:
        return before
    assistant_runs = {
        run_id
        for item in before.conversations
        for message in item.messages
        if message.get("role") == "assistant"
        and (run_id := optional_text(message, "run_id")) is not None
    }
    return replace(before, run_history=backfilled_history(before.run_history, assistant_runs))


def manifest_checks(before: Manifest, now: Manifest) -> list[Check]:
    checks: list[Check] = []
    checks += _rows_check(
        "conversations unchanged",
        [item.row for item in before.conversations],
        [item.row for item in now.conversations],
    )
    checks += _messages_check(before, now)
    checks += run_history_checks(before.run_history, now.run_history)
    checks += _rows_check("approvals unchanged", before.approvals, now.approvals)
    checks += _policy_checks(before, now)
    checks += _rows_check("goals unchanged", before.goals, now.goals)
    checks += _ideas_checks(before, now)
    schedule_problems, schedule_added = row_differences(before.schedules, now.schedules)
    schedules_enabled = sorted(row.get("enabled") is True for row in now.schedules)
    if schedules_enabled != [False, True]:
        schedule_problems.append(f"enabled flags {schedules_enabled}, expected one off and one on")
    checks += _problem_checks("schedules unchanged, one switched off", schedule_problems)
    checks += [
        Check(f"new field schedules.{added} (added by the new engine)", True, "")
        for added in schedule_added
    ]
    checks += _rows_check("devices unchanged", before.devices, now.devices)
    checks += _settings_checks(before, now)
    memory_problems = [
        f"{name}: {digest[:12]} -> {now.memory_sha256.get(name, '')[:12]}"
        for name, digest in before.memory_sha256.items()
        if now.memory_sha256.get(name) != digest
    ]
    checks += _problem_checks("memory files unchanged", memory_problems)
    return checks
