import Foundation
import XCTest
@testable import MaxKit

/// The grant read's orders: a cancelled read keeps the last grants and writes
/// no error, and a request waiting behind a cancelled read is not run in the
/// cancelled task (task 492, review of task 420's onboarding session).
@MainActor
final class OnboardingReadsTests: XCTestCase {

    private func permissions(accessibility: PermissionState) -> Permissions {
        Permissions(accessibility: accessibility, screenRecording: .granted, automation: [], escStop: nil)
    }

    /// The welcome window's task is cancelled in the middle of the read: the
    /// rows Max already reported stay, and no error row takes their place.
    func testACancelledReadKeepsTheLastGrantsAndWritesNoError() async {
        let (reader, fake) = makeReader(steps: [.returns(permissions(accessibility: .granted)), .sleeps])
        await reader.refresh()
        XCTAssertNotNil(reader.permissions)
        XCTAssertNil(reader.errorText)

        let cancelled = Task { await reader.refresh() }
        await Self.wait(for: fake, calls: 2)
        cancelled.cancel()
        await cancelled.value

        XCTAssertEqual(reader.permissions?.accessibility, .granted)
        XCTAssertNil(reader.errorText)
        XCTAssertFalse(reader.isLoading)
    }

    /// The Setup pane asked while the welcome window's read ran, the welcome
    /// window closed and its task was cancelled: the waiting request runs in
    /// the next caller, not in the cancelled task.
    func testACancelledCallerLeavesTheWaitingRequestToTheNextCaller() async {
        let (reader, fake) = makeReader(steps: [.sleeps, .returns(permissions(accessibility: .denied))])
        let first = Task { await reader.refresh() }
        await Self.wait(for: fake, calls: 1)

        // The second caller asks while the first read is in flight: it does
        // not load, and its request waits.
        await reader.refresh()
        XCTAssertNil(reader.permissions)
        XCTAssertTrue(reader.isLoading)

        first.cancel()
        await first.value
        XCTAssertNil(reader.permissions, "the cancelled task ran no second read")
        XCTAssertNil(reader.errorText)

        // The next caller (the Setup pane's own task, or Max becoming active)
        // runs the waiting request.
        await reader.refresh()
        XCTAssertEqual(reader.permissions?.accessibility, .denied)
        XCTAssertNil(reader.errorText)
        XCTAssertFalse(reader.isLoading)
        XCTAssertEqual(fake.calls, 2)
    }

    /// A real failure names the reason, drops the client so the next read
    /// takes maxd's new token, and clears the grants.
    func testAReadFailureNamesTheReasonAndTakesTheNextToken() async {
        let (reader, fake) = makeReader(steps: [
            .returns(permissions(accessibility: .granted)), .fails,
            .returns(permissions(accessibility: .denied)),
        ])
        await reader.refresh()
        await reader.refresh()

        XCTAssertNil(reader.permissions)
        XCTAssertEqual(reader.errorText, "no connection")
        XCTAssertEqual(fake.madeClients, 1, "the failed read dropped the client")

        // maxd restarted with a new token: the next read asks for it again.
        await reader.refresh()
        XCTAssertEqual(reader.permissions?.accessibility, .denied)
        XCTAssertNil(reader.errorText)
        XCTAssertEqual(fake.madeClients, 2)
    }

    /// A refresh asked for during a read runs after it, so a grant given
    /// meanwhile is not lost.
    func testARefreshAskedDuringAReadReadsAgain() async {
        let (reader, fake) = makeReader(steps: [.holds, .returns(permissions(accessibility: .denied))])
        let first = Task { await reader.refresh() }
        await Self.wait(for: fake, calls: 1)
        let second = Task { await reader.refresh() }
        await second.value
        XCTAssertNil(reader.permissions)

        fake.finishFirstRead()
        await first.value

        XCTAssertEqual(reader.permissions?.accessibility, .denied)
        XCTAssertEqual(fake.calls, 2)
    }

    private func makeReader(
        steps: [FakeGrantsReader.Step]
    ) -> (OnboardingGrantsReader, FakeGrantsReader) {
        let fake = FakeGrantsReader(steps: steps)
        let reader = OnboardingGrantsReader(
            makeClient: { [fake] in
                fake.didMakeClient()
                return fake
            },
            failureText: { _ in "no connection" }
        )
        return (reader, fake)
    }

    /// Waits until the fake has served `calls` reads, without a sleep: a
    /// suspending read needs the test to let the reader reach it.
    private static func wait(for fake: FakeGrantsReader, calls: Int) async {
        for _ in 0..<100_000 {
            if fake.calls >= calls { return }
            await Task.yield()
        }
        XCTFail("the reader never reached the fake maxd")
    }
}

/// A maxd whose grant reads follow a script: return, hang until the test ends
/// them, or fail. `Sendable` because the reader may hold it in its own task.
final class FakeGrantsReader: OnboardingGrantsReading, @unchecked Sendable {
    enum Step {
        case returns(Permissions)
        /// Waits like a read on its way to maxd; a cancelled task ends here
        /// with a cancellation.
        case sleeps
        /// Waits until the test ends it, for the order of two callers.
        case holds
        case fails
    }

    private let lock = NSLock()
    private let steps: [Step]
    private var servedCalls = 0
    private var clients = 0
    private var firstRead: CheckedContinuation<Permissions, Error>?

    init(steps: [Step]) {
        self.steps = steps
    }

    var calls: Int { lock.withLock { servedCalls } }
    var madeClients: Int { lock.withLock { clients } }

    func didMakeClient() {
        lock.withLock { clients += 1 }
    }

    /// Ends a hanging first read with the grant the next step would return.
    func finishFirstRead() {
        let continuation = lock.withLock { () -> CheckedContinuation<Permissions, Error>? in
            defer { firstRead = nil }
            return firstRead
        }
        guard let continuation else { return }
        let late = steps.last.flatMap { step -> Permissions? in
            if case .returns(let permissions) = step { return permissions }
            return nil
        }
        continuation.resume(returning: late ?? Permissions(
            accessibility: .denied, screenRecording: .granted, automation: [], escStop: nil
        ))
    }

    func permissions() async throws -> Permissions {
        let step = lock.withLock { () -> Step in
            let step = steps[min(servedCalls, steps.count - 1)]
            servedCalls += 1
            return step
        }
        switch step {
        case .returns(let permissions):
            return permissions
        case .fails:
            throw URLError(.cannotConnectToHost)
        case .sleeps:
            try await Task.sleep(for: .seconds(60))
            return Permissions(accessibility: .denied, screenRecording: .granted, automation: [], escStop: nil)
        case .holds:
            return try await withCheckedThrowingContinuation { continuation in
                lock.withLock { firstRead = continuation }
            }
        }
    }
}
