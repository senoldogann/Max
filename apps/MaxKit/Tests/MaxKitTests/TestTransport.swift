import Foundation

/// Ends a test's fake-engine `URLSession` at teardown.
///
/// It cancels the requests in flight but never invalidates the session. A
/// `ChatSession` can still start a request after the test ends, for example
/// from an unstructured task such as `refreshOpenChat()` or a poll that was
/// suspended when teardown ran. On an invalidated session, Foundation raises
/// "Task created in a session that has been invalidated". XCTest reports that
/// against whichever test runs at the time, so an unrelated test failed on the
/// merge queue (PR 804, `ChatLiveUpdateTests`). A request on a retired session
/// reaches the fake engine, which no longer serves the test's host, and fails
/// with an ordinary `URLError` that the client already handles.
func retireTestTransport(_ transport: URLSession) {
    transport.getAllTasks { tasks in
        for task in tasks { task.cancel() }
    }
}
