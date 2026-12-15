import XCTest
@testable import MaxKit

/// Task 435 (audit M89): what a launch does about the MaxAgent LaunchAgent
/// registration, as one decision over the status macOS reports and the
/// durable record in UserDefaults. Before this, the adapter wrote the
/// attempted flag before registering, so a failed first registration was
/// never retried, and a changed-plist re-register that failed after
/// unregistering left the agent off for good.
final class AgentRegistrationActionTests: XCTestCase {
    private func action(
        status: AgentStatus, attempted: Bool = true, registered: String? = "digest",
        bundled: String? = "digest", reregister: String? = nil
    ) -> AgentRegistrationAction {
        agentRegistrationAction(
            status: status, attempted: attempted, registeredDigest: registered,
            bundledDigest: bundled, reregisterDigest: reregister
        )
    }

    func testTheFirstLaunchRegistersAndRetriesUntilItTakes() {
        XCTAssertEqual(action(status: .notFound, attempted: false, registered: nil), .register)
        XCTAssertEqual(action(status: .notRegistered, attempted: false, registered: nil), .register)
        // Already on at the first launch: record that, register nothing.
        XCTAssertEqual(action(status: .enabled, attempted: false), .markHandled)
        XCTAssertEqual(action(status: .requiresApproval, attempted: false), .markHandled)
    }

    func testAnOwnerWhoTurnedTheAgentOffIsNotFought() {
        XCTAssertEqual(action(status: .notRegistered), .none)
        XCTAssertEqual(action(status: .notFound), .none)
        XCTAssertEqual(action(status: .enabled), .none)
        XCTAssertEqual(action(status: .requiresApproval, registered: "old"), .none)
    }

    func testAChangedPlistIsReregisteredOnce() {
        XCTAssertEqual(action(status: .enabled, registered: "old"), .reregisterPlist)
        // No bundled plist (a development build): nothing to apply.
        XCTAssertEqual(action(status: .enabled, registered: "old", bundled: nil), .none)
    }

    func testAnInterruptedReregisterIsFinished() {
        // Unregistered for the new plist, then registering failed or the app
        // was killed: the recorded intent makes the next launch register.
        XCTAssertEqual(
            action(status: .notRegistered, registered: "old", reregister: "digest"), .register
        )
        // Killed before unregistering: the agent is still on the old plist.
        XCTAssertEqual(
            action(status: .enabled, registered: "old", reregister: "digest"), .reregisterPlist
        )
        // Registering took and only clearing the intent was lost.
        XCTAssertEqual(
            action(status: .enabled, registered: "digest", reregister: "digest"),
            .finishReregister
        )
        // A stale intent from an older bundle, the agent already on this
        // bundle's plist: clear it, so turning the agent off later is final.
        XCTAssertEqual(
            action(status: .enabled, registered: "digest", reregister: "older"),
            .finishReregister
        )
    }

    func testOnlyARegistrationThatReadsOnIsRecordedAsHandled() {
        // Found in the review of task 435: the adapter must write the
        // attempted flag after a successful register that reads on, never
        // before registering or after a throw, or a failed first
        // registration is never retried.
        for status in [AgentStatus.enabled, .requiresApproval, .notRegistered, .notFound] {
            XCTAssertEqual(agentRegistrationRecord(registered: false, statusAfter: status), .nothing)
        }
        XCTAssertEqual(agentRegistrationRecord(registered: true, statusAfter: .enabled), .handled)
        XCTAssertEqual(
            agentRegistrationRecord(registered: true, statusAfter: .requiresApproval), .handled
        )
        XCTAssertEqual(agentRegistrationRecord(registered: true, statusAfter: .notRegistered), .digest)
        XCTAssertEqual(agentRegistrationRecord(registered: true, statusAfter: .notFound), .digest)
    }
}
