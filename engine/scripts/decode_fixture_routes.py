"""The calls that capture each table route from a seeded engine.

``Capture`` records every answer as a live fixture under its route
name; the functions below drive the seeded engine through each route
in ``decode_fixture_table.ROUTES``, using throwaway entities for the
calls that delete, rename or decide.
"""

import base64
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from decode_fixture_attachments import capture_attachments
from decode_fixture_card_picture import capture_card_picture
from decode_fixture_synth import Entry
from decode_fixture_table import ROUTES, Route
from upgrade_client import ApiError, Client, http_json, http_status_json
from upgrade_data import REPORT_ID, report_body
from upgrade_json import Json, JsonObject, as_object, integer, objects, text
from upgrade_runs import wait_for_scripted_text

# The P-256 generator point as an SPKI public key: a throwaway
# enrollment so the proof-key route answers, never a real device key.
_PROOF_KEY = (
    base64.urlsafe_b64encode(
        bytes.fromhex(
            "3059301306072a8648ce3d020106082a8648ce3d03010703420004"
            "6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296"
            "4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5"
        )
    )
    .decode()
    .rstrip("=")
)


class Capture:
    """The fixtures captured so far, by route name."""

    def __init__(self, out: Path, *, omitted_gets: frozenset[str] = frozenset()) -> None:
        self.out = out
        self.omitted_gets = omitted_gets
        self.entries: list[Entry] = []
        self.bodies: dict[str, Json] = {}

    def record(self, route: Route, status: int, body: Json) -> Json:
        name = route.name
        (self.out / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
        self.entries = [e for e in self.entries if e["name"] != name]
        self.entries.append(
            {
                "name": name,
                "file": f"{name}.json",
                "route": f"{route.method} {route.template}",
                "swift_type": route.swift_type,
                "kind": route.kind,
                "source": "live",
                "status": status,
            }
        )
        self.bodies[name] = body
        return body

    def record_bytes(self, route: Route, status: int, data: bytes) -> None:
        """Record one route whose answer is a file, not JSON."""
        name = route.name
        (self.out / f"{name}.bin").write_bytes(data)
        self.entries = [e for e in self.entries if e["name"] != name]
        self.entries.append(
            {
                "name": name,
                "file": f"{name}.bin",
                "route": f"{route.method} {route.template}",
                "swift_type": route.swift_type,
                "kind": route.kind,
                "source": "live",
                "status": status,
            }
        )
        self.bodies[name] = {}

    def synthesise(self, name: str, from_name: str) -> Json:
        """Record ``name`` as a copy of another route's answer."""
        route = next(item for item in ROUTES if item.name == name)
        body = self.bodies[from_name]
        (self.out / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
        self.entries.append(
            {
                "name": name,
                "file": f"{name}.json",
                "route": f"{route.method} {route.template}",
                "swift_type": route.swift_type,
                "kind": route.kind,
                "source": "synthesised",
                "status": 201,
            }
        )
        self.bodies[name] = body
        return body

    def synthesise_body(self, name: str, body: Json, status: int = 200) -> Json:
        """Record a synthetic answer, unless this GET is absent from the baseline."""
        if name in self.omitted_gets:
            return None
        route = next(item for item in ROUTES if item.name == name)
        (self.out / f"{name}.json").write_text(json.dumps(body, indent=2) + "\n")
        self.entries = [e for e in self.entries if e["name"] != name]
        self.entries.append(
            {
                "name": name,
                "file": f"{name}.json",
                "route": f"{route.method} {route.template}",
                "swift_type": route.swift_type,
                "kind": route.kind,
                "source": "synthesised",
                "status": status,
            }
        )
        self.bodies[name] = body
        return body

    def call(
        self,
        client: Client,
        name: str,
        path: str,
        body: JsonObject | None,
        headers: dict[str, str],
    ) -> Json:
        if name in self.omitted_gets:
            return None
        route = next(item for item in ROUTES if item.name == name)
        status, answer = http_status_json(
            route.method, client.base_url + path, body, client.headers(client.token) | headers
        )
        if route.kind == "void":
            return self.record(route, status, {"status": status})
        return self.record(route, status, answer)


def _first(rows: Json, what: str) -> JsonObject:
    listed = objects(rows)
    if not listed:
        raise ApiError(f"capture needs one {what}; the seeded engine listed none")
    return listed[0]


def _wait_state(client: Client, conversation_id: str, run_id: str, states: tuple[str, ...]) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        rows = objects(client.get(f"/v1/conversations/{conversation_id}/messages"))
        for row in rows:
            if row.get("run_id") == run_id and row.get("run_state") in states:
                return
        time.sleep(0.1)
    raise ApiError(f"run {run_id} did not reach {states}")


def _wait_run_finished(client: Client, run_id: str) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        active = objects(client.get("/v1/runs/active"))
        if all(row.get("id") != run_id for row in active):
            return
        time.sleep(0.1)
    raise ApiError(f"run {run_id} was still active after 30 s")


def _events(client: Client, capture: Capture, run_id: str) -> None:
    if "run-events" in capture.omitted_gets:
        return
    route = next(item for item in ROUTES if item.name == "run-events")
    request = urllib.request.Request(
        f"{client.base_url}/v1/runs/{run_id}/events",
        headers=client.headers(client.token),
    )
    lines: list[str] = []
    with urllib.request.urlopen(request, timeout=30) as response:
        for raw in response:
            line = raw.decode(errors="replace").rstrip("\n")
            lines.append(line)
            if '"type": "done"' in line or '"type":"done"' in line:
                break
            if '"type": "error"' in line or '"type":"error"' in line:
                break
    (capture.out / "run-events.txt").write_text("\n".join(lines) + "\n")
    capture.entries.append(
        {
            "name": "run-events",
            "file": "run-events.txt",
            "route": f"{route.method} {route.template}",
            "swift_type": route.swift_type,
            "kind": "sse",
            "source": "live",
            "status": 200,
        }
    )
    capture.bodies["run-events"] = {}


def _pair_throwaway(client: Client, capture: Capture, name: str) -> int:
    code = text(as_object(capture.bodies["pairing-create"]), "code")
    exchanged = as_object(
        http_json(
            "POST",
            client.base_url + "/v1/pairing/exchange",
            {"code": code, "device_name": name},
            {"X-Max-API": str(client.api_version)},
        )
    )
    return integer(exchanged, "device_id")


def capture_scripted(client: Client, capture: Capture, data_dir: Path) -> None:
    """Every route except the schedule routes, on the seeded engine."""
    call = capture.call
    call(client, "health", "/v1/health", None, {})
    call(client, "version", "/v1/version", None, {})
    report = call(client, "permissions", "/v1/permissions", None, {})
    # The ask route is Mac-listener only and raises a system dialog, so the
    # seeded engine is never asked; the app decodes the same report (task 440).
    capture.synthesise_body("permission-request", report, 200)
    conversations = call(client, "conversations", "/v1/conversations", None, {})
    conversation_id = text(_first(conversations, "conversation"), "id")
    call(client, "conversation", f"/v1/conversations/{conversation_id}", None, {})
    _capture_conversation_change(client, capture, conversation_id)
    call(client, "messages", f"/v1/conversations/{conversation_id}/messages", None, {})
    _capture_attachment(client, capture, conversation_id)
    capture_attachments(client, capture, conversation_id)
    capture_card_picture(client, capture, data_dir)
    throwaway = _capture_chat(client, capture)
    _capture_approvals(client, capture)
    _capture_goals_ideas(client, capture)
    call(client, "activity", "/v1/activity?limit=200", None, {})
    call(client, "feed", "/v1/feed?limit=200", None, {})
    # After the attachment upload: the listing then carries at least one
    # live row, and the enum slots' other values are synthesised.
    call(client, "library", "/v1/library?limit=200", None, {})
    memory = as_object(call(client, "memory", "/v1/memory/soul", None, {}))
    call(
        client,
        "memory-write",
        "/v1/memory/soul",
        {"content": text(memory, "content"), "base_sha256": text(memory, "sha256")},
        {},
    )
    call(client, "memory-changes", "/v1/memory-changes?limit=200", None, {})
    _capture_runs(client, capture, conversation_id)
    _capture_revisions(client, capture)
    _capture_located_send(client, capture, throwaway)
    call(client, "conversation-delete", f"/v1/conversations/{throwaway}", None, {})
    _capture_feed_and_models(client, capture)
    _capture_run_resume(capture)
    _capture_message_drafts(capture)
    _capture_secret_settings(client, capture)
    _capture_push_preferences(client, capture)
    _capture_browser_profile(capture)
    _capture_needs_you(client, capture)
    capture_browser_teach(client, capture)
    _capture_policy_devices(client, capture)


def _capture_feed_and_models(client: Client, capture: Capture) -> None:
    # This catalogue is built in; no credentials or provider requests.
    _capture_json_get(
        client, capture, "provider-models", "/v1/providers/claude-subscription/models"
    )
    _capture_json_get(client, capture, "feed-prompt", "/v1/feed/prompt")
    prompt: JsonObject = {"prompt": "Fixture feed."}
    if "feed-prompt" in capture.omitted_gets:
        # The prompt and generation routes arrived together. Only the
        # writes get synthetic bodies when the tagged schema predates them.
        capture.synthesise_body(
            "feed-prompt-save", {**prompt, "updated_at": "2026-01-02T03:04:05Z"}
        )
        capture.synthesise("feed-generate", "message-send")
        return
    capture.call(client, "feed-prompt-save", "/v1/feed/prompt", prompt, {})
    created = as_object(capture.call(client, "feed-generate", "/v1/feed/generate", None, {}))
    _wait_run_finished(client, text(created, "run_id"))


def _capture_json_get(client: Client, capture: Capture, name: str, path: str) -> None:
    """Capture a JSON GET with exactly 200, unless absent from the tagged schema."""
    if name in capture.omitted_gets:
        return
    status, answer = http_status_json(
        "GET", client.base_url + path, None, client.headers(client.token)
    )
    if status != 200:
        raise ApiError(f"GET {path} answered {status}, expected 200", status=status)
    capture.record(next(item for item in ROUTES if item.name == name), status, answer)


def capture_browser_teach(client: Client, capture: Capture) -> None:
    """Capture status when advertised; decode the Mac-only outcomes without launching Chrome."""
    idle: JsonObject = {"phase": None, "lesson_id": None, "steps": 0, "issue": None, "review": []}
    features = as_object(capture.bodies["version"]).get("features")
    if isinstance(features, list) and "browser_teach" in features:
        capture.call(client, "browser-teach", "/v1/browser-teach", None, {})
    else:
        capture.synthesise_body("browser-teach", idle)
    # The scripted seed does not offer Teach and the baseline may predate it.
    # These responses test decoding, not lesson execution or authorisation.
    lesson: JsonObject = {**idle, "phase": "recording", "lesson_id": "a" * 32}
    capture.synthesise_body("browser-teach-start", lesson)
    capture.synthesise_body(
        "browser-teach-stop", {**lesson, "phase": "review", "steps": 1, "review": ["click"]}
    )
    capture.synthesise_body("browser-teach-discard", idle)
    capture.synthesise_body("browser-teach-save", idle)


def _capture_conversation_change(client: Client, capture: Capture, conversation_id: str) -> None:
    """The change token, live if the engine declares it."""
    _capture_json_get(
        client, capture, "conversation-change", f"/v1/conversations/{conversation_id}/change"
    )


# A 1x1 transparent PNG: the picture the attachment capture stores
# and reads back, so the fixture is a real image's bytes.
_FIXTURE_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII="
)


def _raw_request(
    client: Client, method: str, path: str, data: bytes | None, headers: dict[str, str]
) -> tuple[int, bytes]:
    """One request whose body or answer is bytes, not JSON."""
    request = urllib.request.Request(
        client.base_url + path,
        data=data,
        method=method,
        headers=client.headers(client.token) | headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise ApiError(f"{method} {path} -> {error.code}: {detail}", status=error.code) from error


def _capture_attachment(client: Client, capture: Capture, conversation_id: str) -> None:
    """Store one picture, then capture reading it back (task 623).

    The upload is setup, as the pairing exchange is: MaxKit calls
    only the read, so only the read has a table row. The route is in
    the baseline tag too, so the capture is live on both engines.
    """
    if "attachment-read" in capture.omitted_gets:
        return
    attachment_id = str(uuid.uuid4())
    status, _ = _raw_request(
        client,
        "PUT",
        f"/v1/attachments/{attachment_id}",
        _FIXTURE_PNG,
        {
            "Content-Type": "image/png",
            "X-Max-Conversation-Id": conversation_id,
            "X-Max-Filename": "drawing.png",
        },
    )
    if status != 201:
        raise ApiError(f"attachment upload answered {status}, expected 201", status=status)
    status, data = _raw_request(client, "GET", f"/v1/attachments/{attachment_id}", None, {})
    if status != 200:
        raise ApiError(f"attachment read answered {status}, expected 200", status=status)
    route = next(item for item in ROUTES if item.name == "attachment-read")
    capture.record_bytes(route, status, data)


def _capture_chat(client: Client, capture: Capture) -> str:
    """Return the throwaway chat for the optional located send after the required runs."""
    call = capture.call
    created = as_object(
        call(
            client,
            "conversations-create",
            "/v1/conversations",
            {"title": "Fixture conversation"},
            {},
        )
    )
    throwaway = text(created, "id")
    call(
        client,
        "conversation-rename",
        f"/v1/conversations/{throwaway}",
        {"title": "Fixture renamed"},
        {},
    )
    call(
        client,
        "conversation-approval-mode",
        f"/v1/conversations/{throwaway}",
        {"approval_mode": "ask_risky"},
        {},
    )
    sent = as_object(
        call(
            client,
            "message-send",
            f"/v1/conversations/{throwaway}/messages",
            {"text": "Fixture question."},
            {},
        )
    )
    _wait_state(client, throwaway, text(sent, "run_id"), ("done", "error"))
    queued = as_object(
        call(
            client,
            "message-send-queued",
            f"/v1/conversations/{throwaway}/messages/{uuid.uuid4()}",
            {"text": "Fixture queued question."},
            {},
        )
    )
    _wait_state(client, throwaway, text(queued, "run_id"), ("done", "error"))
    _events(client, capture, text(sent, "run_id"))
    _capture_run_steps(client, capture, text(sent, "run_id"))
    _capture_live_activity_tokens(client, capture, text(sent, "run_id"))
    return throwaway


def _capture_located_send(client: Client, capture: Capture, throwaway: str) -> None:
    """A send carrying the phone's location (task 460), behind
    `turn_location`; an older baseline has no such route, so its
    fixture is copied from the queued send and marked synthesised."""
    features = as_object(capture.bodies["version"]).get("features")
    if not isinstance(features, list) or "turn_location" not in features:
        capture.synthesise("message-send-located", "message-send-queued")
        return
    client.request("PUT", "/v1/turn-location", {"enabled": True}, {})
    try:
        located = as_object(
            capture.call(
                client,
                "message-send-located",
                f"/v1/conversations/{throwaway}/located-messages/{uuid.uuid4()}",
                {
                    "text": "Fixture located question.",
                    "location": {"latitude": 65.01, "longitude": 25.47, "accuracy_m": 812},
                },
                {},
            )
        )
        _wait_state(client, throwaway, text(located, "run_id"), ("done", "error"))
    finally:
        client.request("PUT", "/v1/turn-location", {"enabled": False}, {})


def _capture_run_steps(client: Client, capture: Capture, run_id: str) -> None:
    """A finished run's steps (task 539), behind ``activity_run_steps``;
    an older baseline has no such route, so its fixture is built here."""
    features = as_object(capture.bodies["version"]).get("features")
    if isinstance(features, list) and "activity_run_steps" in features:
        capture.call(client, "run-steps", f"/v1/runs/{run_id}/steps", None, {})
    else:
        capture.synthesise_body("run-steps", {"run_id": run_id, "groups": []})


def _capture_live_activity_tokens(client: Client, capture: Capture, run_id: str) -> None:
    """The Live Activity token uploads (task 617), behind ``live_activity``;
    an older baseline has no such routes, so their 204 answers are built here."""
    features = as_object(capture.bodies["version"]).get("features")
    token: JsonObject = {"token": "cd" * 32, "environment": "sandbox"}
    start = "/v1/devices/me/live-activity-start-token"
    if isinstance(features, list) and "live_activity" in features:
        capture.call(client, "live-activity-start-token", start, token, {})
        capture.call(
            client, "live-activity-run-token", f"/v1/runs/{run_id}/live-activity-token", token, {}
        )
        capture.call(client, "live-activity-start-token-clear", start, None, {})
    else:
        for name in (
            "live-activity-start-token",
            "live-activity-run-token",
            "live-activity-start-token-clear",
        ):
            capture.synthesise_body(name, {"status": 204}, 204)


def _capture_revisions(client: Client, capture: Capture) -> None:
    """Edit and regenerate one message of a throwaway conversation.

    The two routes sit behind the ``message_edit`` feature. An engine
    that does not list it (an older baseline) has no such routes, so
    their fixtures are copied from the send answer and marked
    synthesised: the app decodes the same ``CreatedRun`` either way.
    """
    features = as_object(capture.bodies["version"]).get("features")
    if not isinstance(features, list) or "message_edit" not in features:
        capture.synthesise("message-edit", "message-send")
        capture.synthesise("message-regenerate", "message-send")
        return
    call = capture.call
    created = as_object(client.post("/v1/conversations", {"title": "Fixture revision chat"}))
    throwaway = text(created, "id")
    message_id = uuid.uuid4()
    sent = as_object(
        client.request(
            "PUT",
            f"/v1/conversations/{throwaway}/messages/{message_id}",
            {"text": "Fixture revision question."},
            {},
        )
    )
    _wait_run_finished(client, text(sent, "run_id"))
    edited = as_object(
        call(
            client,
            "message-edit",
            f"/v1/conversations/{throwaway}/messages/{message_id}/edit",
            {"text": "Fixture edited question."},
            {},
        )
    )
    _wait_run_finished(client, text(edited, "run_id"))
    regenerated = as_object(
        call(
            client,
            "message-regenerate",
            f"/v1/conversations/{throwaway}/messages/{message_id}/regenerate",
            None,
            {},
        )
    )
    _wait_run_finished(client, text(regenerated, "run_id"))
    call(client, "conversation-delete", f"/v1/conversations/{throwaway}", None, {})


def _capture_run_resume(capture: Capture) -> None:
    """The resume route's fixture, copied from the send answer.

    The seeded engine's runs finish, so it holds no cut-off run a
    resume could continue, and a baseline predates the route
    altogether. The answer is the same ``CreatedRun`` either way, so
    the fixture is synthesised from ``message-send`` and marked as
    such, the revision routes' baseline rule (task 346).
    """
    capture.synthesise("run-resume", "message-send")


def _capture_message_drafts(capture: Capture) -> None:
    """Draft-card actions touch Messages, so the seeded capture synthesises them."""
    base: JsonObject = {
        "id": "draft-fixture",
        "to": "+15551234567",
        "text": "Fixture message.",
        "status": "sent",
        "revision": "a" * 64,
    }
    capture.synthesise_body("message-draft", {**base, "status": "pending"})
    capture.synthesise_body("message-draft-send", base)
    capture.synthesise_body("message-draft-edit", {**base, "status": "pending"})
    capture.synthesise_body("message-draft-discard", {**base, "status": "discarded"})


def _capture_policy_devices(client: Client, capture: Capture) -> None:
    call = capture.call
    policy = as_object(call(client, "policy", "/v1/policy", None, {}))
    changed = as_object(
        call(
            client,
            "policy-category",
            "/v1/policy/categories/memory",
            {"choice": "ask"},
            {"If-Match": f'"{integer(policy, "revision")}"'},
        )
    )
    # Turning Never ask off tightens, so it needs no device proof.
    call(
        client,
        "policy-never-ask",
        "/v1/policy/never-ask",
        {"enabled": False},
        {"If-Match": f'"{integer(changed, "revision")}"'},
    )
    call(client, "policy-challenge", "/v1/policy/challenges", {}, {})
    # No rule can be seeded while creation is gated off, and a
    # baseline predates the route; the answer is the same policy.
    capture.synthesise_body("policy-site-rule", policy)
    _capture_devices(client, capture)
    call(
        client,
        "push-token",
        "/v1/devices/me/push-token",
        {"token": "ab" * 32, "environment": "sandbox"},
        {},
    )
    call(client, "report", f"/v1/reports/{REPORT_ID}", report_body(client.api_version), {})
    # Last: enrolling a proof key makes later loosening calls ask for
    # a proof this capture cannot sign.
    call(client, "proof-key", "/v1/devices/self/proof-key", {"proof_public_key": _PROOF_KEY}, {})


def _capture_approvals(client: Client, capture: Capture) -> None:
    call = capture.call
    call(client, "approvals", "/v1/approvals?status=pending&limit=100", None, {})
    created = as_object(client.post("/v1/conversations", {"title": "Fixture approval"}))
    conversation_id = text(created, "id")
    client.request(
        "PATCH", f"/v1/conversations/{conversation_id}", {"approval_mode": "ask_risky"}, {}
    )
    sent = as_object(
        client.post(
            f"/v1/conversations/{conversation_id}/messages", {"text": "Fixture approval question."}
        )
    )
    run_id = text(sent, "run_id")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        pending = objects(client.get("/v1/approvals?status=pending&limit=100"))
        mine = [row for row in pending if row.get("run_id") == run_id]
        if mine:
            # The list fixture carries a pending row too.
            capture.record(
                next(item for item in ROUTES if item.name == "approvals"),
                200,
                client.get("/v1/approvals?status=pending&limit=100"),
            )
            call(
                client,
                "approval-decision",
                f"/v1/approvals/{text(mine[0], 'id')}/decision",
                {"allow": True},
                {},
            )
            _wait_state(client, conversation_id, run_id, ("done", "error"))
            return
        time.sleep(0.1)
    raise ApiError("no pending approval appeared for the fixture run")


def _capture_goals_ideas(client: Client, capture: Capture) -> None:
    call = capture.call
    call(client, "goals", "/v1/goals", None, {})
    goal = as_object(
        call(
            client, "goal-create", "/v1/goals", {"title": "Fixture goal", "category": "fixture"}, {}
        )
    )
    goal_id = text(goal, "id")
    call(client, "goal-update", f"/v1/goals/{goal_id}", {"progress_note": "Fixture progress."}, {})
    call(client, "goal-delete", f"/v1/goals/{goal_id}", None, {})
    ideas = call(client, "ideas", "/v1/ideas", None, {})
    refresh = as_object(call(client, "ideas-refresh", "/v1/ideas/refresh", {}, {}))
    # The refresh run takes its scripted turn now, before the stop
    # run that follows expects the stoppable one.
    _wait_run_finished(client, text(refresh, "run_id"))
    if objects(ideas):
        call(
            client,
            "idea-dismiss",
            f"/v1/ideas/{text(_first(ideas, 'idea'), 'id')}/dismiss",
            None,
            {},
        )
    else:
        raise ApiError("capture needs one idea to dismiss; the seeded engine listed none")


def _capture_runs(client: Client, capture: Capture, conversation_id: str) -> None:
    call = capture.call
    sent = as_object(
        client.post(
            f"/v1/conversations/{conversation_id}/messages", {"text": "Fixture stop question."}
        )
    )
    run_id = text(sent, "run_id")
    wait_for_scripted_text(client, run_id)
    _wait_state(client, conversation_id, run_id, ("running", "done", "error"))
    call(client, "runs-active", "/v1/runs/active", None, {})
    call(client, "run-stop", f"/v1/runs/{run_id}/stop", {}, {})
    _wait_state(client, conversation_id, run_id, ("done", "error"))
    call(client, "runs-stop", "/v1/runs/stop", {}, {})


def _capture_devices(client: Client, capture: Capture) -> None:
    call = capture.call
    call(client, "pairing-create", "/v1/pairing", {}, {})
    pending_id = _pair_throwaway(client, capture, "Fixture pending device")
    call(client, "pairing-pending", "/v1/pairing/pending", None, {})
    call(
        client,
        "pairing-decision",
        f"/v1/pairing/pending/{pending_id}/decision",
        {"allow": False},
        {},
    )
    devices = call(client, "devices", "/v1/devices", None, {})
    paired = [row for row in objects(devices) if row.get("kind") == "paired"]
    if not paired:
        raise ApiError("capture needs a paired device; the seeded engine listed none")
    device_id = integer(paired[0], "id")
    call(client, "device-rename", f"/v1/devices/{device_id}", {"name": "Fixture device"}, {})
    call(client, "pairing-create", "/v1/pairing", {}, {})
    revoke_id = _pair_throwaway(client, capture, "Fixture revoke device")
    client.post(f"/v1/pairing/pending/{revoke_id}/decision", {"allow": True})
    call(client, "device-revoke", f"/v1/devices/{revoke_id}", None, {})


def capture_schedules(client: Client, capture: Capture) -> None:
    """The schedule routes, after the restart under the real provider."""
    call = capture.call
    call(client, "schedules", "/v1/schedules", None, {})
    created = as_object(
        call(
            client,
            "schedule-create",
            "/v1/schedules",
            {
                "prompt": "Fixture schedule.",
                "kind": "cron",
                "cron": "0 9 1 1 *",
                "timezone": "Europe/Helsinki",
                "enabled": False,
            },
            {},
        )
    )
    schedule_id = text(created, "id")
    call(
        client,
        "schedule-update",
        f"/v1/schedules/{schedule_id}",
        {"prompt": "Fixture schedule edited."},
        {},
    )
    call(
        client,
        "schedule-approval-mode",
        f"/v1/schedules/{schedule_id}",
        {"approval_mode": "ask_risky"},
        {},
    )
    call(client, "schedule-delete", f"/v1/schedules/{schedule_id}", None, {})
    # The read is real where present; setting is still synthesised to avoid pausing the seed.
    _capture_json_get(client, capture, "scheduler-hold", "/v1/schedules/hold")
    capture.synthesise_body(
        "scheduler-hold-set", {"paused": True, "updated_at": "2026-01-02T03:04:05Z"}
    )
    # The location opt-in (task 460): the read is real where present; setting is
    # synthesised so the capture leaves it as it found it.
    _capture_json_get(client, capture, "turn-location", "/v1/turn-location")
    capture.synthesise_body("turn-location-set", {"enabled": True})
    # The created schedule is disabled, so a live Run now would refuse
    # with 409; both answers are built here and the enum variants for
    # `state` and `status` follow from ENUM_SLOTS in the capture.
    capture.synthesise_body(
        "schedule-run",
        {
            "run_id": "fixture-run",
            "conversation_id": "fixture-chat",
            "schedule_id": schedule_id,
            "state": "started",
        },
        status=202,
    )
    capture.synthesise_body(
        "schedule-runs",
        [
            {
                "id": "fixture-run",
                "status": "done",
                "created_at": "2026-01-01T00:00:00+00:00",
                "finished_at": "2026-01-01T00:01:00+00:00",
            }
        ],
    )


# The four switches as the route answers them with nothing waiting.
_PUSH_PREFERENCES: JsonObject = {
    "kinds": [
        {"kind": kind, "enabled": True, "locked": None}
        for kind in ("approval", "finished", "blocked", "question")
    ]
}


def _capture_push_preferences(client: Client, capture: Capture) -> None:
    """Push switches: live where advertised, synthesised on a baseline."""
    features = as_object(capture.bodies["version"]).get("features")
    live = isinstance(features, list) and "push_preferences" in features
    if live:
        capture.call(client, "push-preferences", "/v1/push-preferences", None, {})
        capture.call(
            client, "push-preference-set", "/v1/push-preferences/blocked", {"enabled": True}, {}
        )
    else:
        capture.synthesise_body("push-preferences", _PUSH_PREFERENCES)
        capture.synthesise_body("push-preference-set", _PUSH_PREFERENCES)


# One secret card as the routes answer it. The seeded engine has no
# card to save or cancel (a card is raised by a run's request_secret
# tool, and the save needs the Mac's vault), and a baseline engine
# predates the routes, so the save and cancel fixtures are built
# here and marked synthesised; the list is captured live where the
# route exists.
_SECRET_ROW: JsonObject = {
    "id": "fixture-secret-request",
    "run_id": "fixture-run",
    "label": "Fixture secret",
    "reason": "Fixture reason.",
    "site": "fixture.example",
    "kind": "password",
    "status": "pending",
    "entry_ref": None,
    "created_at": "2026-01-01T00:00:00+00:00",
    "decided_at": None,
    "decided_by_device": None,
    "decided_credential_kind": None,
    "conversation_id": None,
}


# One waiting row of each kind the list names, for an engine that answers
# the route with nothing waiting yet or predates it.
_NEEDS_YOU_BODY: JsonObject = {
    "count": 3,
    "items": [
        {
            "id": "fixture-approval",
            "kind": "approval",
            "run_id": "fixture-run",
            "conversation_id": "fixture-conversation",
            "title": "Fixture approval.",
            "since": "2026-01-01T00:00:00+00:00",
        },
        {
            "id": "fixture-question",
            "kind": "question",
            "run_id": "fixture-run",
            "conversation_id": "fixture-conversation",
            "title": "Fixture question?",
            "since": "2026-01-01T00:00:00+00:00",
        },
        {
            "id": "fixture-blocked",
            "kind": "blocked",
            "run_id": "fixture-run",
            "conversation_id": "fixture-conversation",
            "title": "Fixture blocked run.",
            "since": "2026-01-01T00:00:00+00:00",
        },
    ],
}


def _capture_needs_you(client: Client, capture: Capture) -> None:
    """The Needs you list, live where it carries rows.

    A seeded engine may have nothing waiting yet; it records the
    three-row body, so the list fixture always decodes and covers every
    kind. A baseline engine predates the route and is listed in
    ``omitted_gets``. Any other answer, including a 404, is an error and
    is not masked with a synthetic body.
    """
    if "needs-you" in capture.omitted_gets:
        return
    status, answer = http_status_json(
        "GET", client.base_url + "/v1/needs-you", None, client.headers(client.token)
    )
    if status != 200:
        raise ApiError(f"GET /v1/needs-you answered {status}, expected 200", status=status)
    route = next(item for item in ROUTES if item.name == "needs-you")
    if isinstance(answer, dict) and objects(as_object(answer).get("items")):
        capture.record(route, status, answer)
        return
    capture.synthesise_body("needs-you", _NEEDS_YOU_BODY)


def _capture_secret_settings(client: Client, capture: Capture) -> None:
    """The secret-card list and the settings read, live where served.

    Saving settings stops the engine for its restart, so both save
    fixtures are synthesised rather than called; the Claude save
    decodes no body either way, and the settings save's answer is
    the saved file and the restart that follows it.
    """
    _capture_json_get(
        client, capture, "secret-requests", "/v1/secret-requests?status=pending&limit=100"
    )
    capture.synthesise_body("secret-save", {**_SECRET_ROW, "status": "saved"})
    capture.synthesise_body("secret-cancel", {**_SECRET_ROW, "status": "cancelled"})
    _capture_json_get(client, capture, "settings", "/v1/settings")
    capture.synthesise_body("settings-save", {"restart_follows": True, "path": "settings.json"})
    capture.synthesise_body("settings-claude", {"status": 200})
    # The phone's Claude choice is the same two fields; saving it stops the
    # engine for its restart, so both fixtures are synthesised (task 629).
    capture.synthesise_body(
        "settings-claude-choice", {"claude_model": "", "claude_effort": "default"}
    )
    capture.synthesise_body(
        "settings-claude-choice-save", {"claude_model": "", "claude_effort": "default"}
    )
    # The switch read is the running value; saving it stops the engine
    # for its restart, so both fixtures are synthesised (task 698).
    capture.synthesise_body("settings-instant-commands", {"instant_commands": 1})
    capture.synthesise_body(
        "settings-instant-commands-save", {"restart_follows": True, "path": "settings.json"}
    )
    _capture_json_get(client, capture, "daily-idea-setting", "/v1/settings/daily-ideas")
    capture.synthesise_body("daily-idea-setting-save", {"status": 204}, status=204)
    capture.synthesise_body(
        "privacy",
        {
            "conversations": 1,
            "messages": 2,
            "goals": 0,
            "schedules": 0,
            "paired_devices": 1,
            "memory_bytes": 128,
        },
    )
    capture.synthesise_body("privacy-export", {"status": 200})
    # The tick starts off and an import needs the owner's Chrome closed,
    # so the history answers are synthesised, never called.
    capture.synthesise_body(
        "chrome-history", {"consent": False, "imported_count": 0, "imported_at": None}
    )
    # A delete is synthesised like the import: the baseline engine has
    # no such route, and its answer is the empty, tick-off status.
    capture.synthesise_body(
        "chrome-history-delete",
        {"consent": False, "imported_count": 0, "imported_at": None},
    )
    capture.synthesise_body(
        "chrome-history-consent",
        {"consent": True, "imported_count": 2, "imported_at": "2026-01-02T03:04:05Z"},
    )
    capture.synthesise_body(
        "chrome-history-import",
        {
            "imported": 2,
            "skipped_non_web": 1,
            "skipped_too_old": 0,
            "skipped_over_cap": 0,
            "earliest_visited_at": "2026-01-01T03:04:05Z",
            "latest_visited_at": "2026-01-02T03:04:05Z",
            "imported_at": "2026-01-02T03:04:05Z",
        },
    )
    # An erase would wipe the seeded engine the capture reads, so its
    # answer is synthesised, never called.
    capture.synthesise_body(
        "privacy-erase",
        {
            "erased": True,
            "removed_rows": 3,
            "removed_paths": 12,
            "unpaired_devices": 1,
            "failed_paths": [],
        },
    )


def _capture_browser_profile(capture: Capture) -> None:
    """The Chrome sign-in routes, synthesised rather than called.

    Calling them would copy the owner's real Chrome profile into
    the seeded engine and open a real Chrome window on it, and a
    baseline engine predates the routes, so both fixtures are
    built here and marked synthesised, as the secret save is.
    """
    capture.synthesise_body(
        "browser-import-chrome",
        {
            "source_profile": "Default",
            "readable_cookies": 7,
            "copied": [{"name": "Cookies", "byte_size": 8192}],
            "staging_left": None,
        },
    )
    capture.synthesise_body("browser-sign-in-window", {"opened": True})
