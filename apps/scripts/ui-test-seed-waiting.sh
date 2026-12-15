# Seed the waiting scheduled run the Mac waiting-approval phase taps.
# Sourced by run-ui-tests.sh; uses its data_dir and MAX_PORT. POSIX sh.
#
# A one-off ask_risky schedule due in ten seconds, naming the scripted
# provider explicitly: a create body that omits the provider is refused
# while maxd runs the scripted provider (a schedule left to follow
# settings could never run there), while naming the configured provider
# is accepted, and schedules run on the configured provider. The
# approvals fixture makes the run's first turn ask through the real
# approval gate, so the run pends. Creating a schedule wakes the
# scheduler, which also checks at least once a minute, so the seed waits
# for the pending approval itself instead of sleeping a fixed time: the
# test then starts with the waiting row already there. The token is read
# from the phase data directory and never printed.
seed_waiting_scheduled_run() {
  python3 - "$data_dir/local-device-token" "$MAX_PORT" <<'PYEOF'
import datetime, json, sys, time, urllib.error, urllib.request

with open(sys.argv[1]) as token_file:
    token = token_file.read().strip()
base = "http://127.0.0.1:" + sys.argv[2]


def call(method, path, body=None):
    request = urllib.request.Request(
        base + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "X-Max-API": "3",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")
        raise RuntimeError(f"{method} {path} answered {error.code}: {detail}")


run_at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=10)
try:
    schedule = call(
        "POST",
        "/v1/schedules",
        {
            "prompt": "E2E waiting scheduled run: send the reply.",
            "kind": "once",
            "run_at": run_at.isoformat().replace("+00:00", "Z"),
            "timezone": "Etc/UTC",
            "approval_mode": "ask_risky",
            "provider": "scripted",
            "enabled": True,
        },
    )
except (RuntimeError, urllib.error.URLError) as error:
    raise SystemExit(f"seeding the waiting scheduled run failed: {error}")
deadline = time.time() + 120
last_error = "no pending approval yet"
while time.time() < deadline:
    try:
        approvals = call("GET", "/v1/approvals")
    except (RuntimeError, urllib.error.URLError) as error:
        # One transient answer must not end the wait; the deadline does.
        last_error = str(error)
        time.sleep(1)
        continue
    if any(
        approval.get("schedule_id") == schedule["id"]
        and approval.get("status") == "pending"
        for approval in approvals
    ):
        print("waiting scheduled run is pending on an approval", flush=True)
        break
    time.sleep(1)
else:
    raise SystemExit(
        f"waiting scheduled run did not pend on an approval in 120 s ({last_error})"
    )
PYEOF
}
