"""The bound for test waits that end on an event, never on a clock."""

#: How long a test waits for something it expects (a server to start, a run
#: to finish, an event to be set) before it fails instead of hanging.
#:
#: This is a hang guard, not a speed check. Tests must not assert an upper
#: bound on real elapsed time: a machine with a load average in the hundreds
#: (parallel test suites, Chromium launches) can take several seconds to
#: schedule a coroutine or answer a local request, and a tight bound turns that
#: into a false failure. A wait that passes has its answer long before this.
HANG_GUARD_SECONDS = 60.0
