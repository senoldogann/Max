import Foundation
import XCTest
@testable import MaxKit

/// The pure mapping from `SMAppService.Status` raw values to the agent status
/// the onboarding step and the menu bar show.
final class AgentStatusTests: XCTestCase {

    func testEverySMAppServiceStatusMaps() {
        // Apple's raw values: notRegistered, enabled, requiresApproval, notFound.
        XCTAssertEqual(agentStatus(rawValue: 0), .notRegistered)
        XCTAssertEqual(agentStatus(rawValue: 1), .enabled)
        XCTAssertEqual(agentStatus(rawValue: 2), .requiresApproval)
        XCTAssertEqual(agentStatus(rawValue: 3), .notFound)
    }

    func testAnUnknownStatusReadsAsNotFound() {
        XCTAssertEqual(agentStatus(rawValue: 4), .notFound)
        XCTAssertEqual(agentStatus(rawValue: -1), .notFound)
    }

    func testOnlyRequiresApprovalNeedsTheLoginItemsPane() {
        XCTAssertTrue(AgentStatus.requiresApproval.needsApproval)
        XCTAssertFalse(AgentStatus.enabled.needsApproval)
        XCTAssertFalse(AgentStatus.notRegistered.needsApproval)
        XCTAssertFalse(AgentStatus.notFound.needsApproval)
    }

    func testOnlyNotRegisteredCanRegisterAgain() {
        XCTAssertTrue(AgentStatus.notRegistered.canRegister)
        XCTAssertFalse(AgentStatus.enabled.canRegister)
        XCTAssertFalse(AgentStatus.requiresApproval.canRegister)
        XCTAssertTrue(AgentStatus.notFound.canRegister)
    }

    func testLabelsAndDetailsComeFromTheCatalog() {
        XCTAssertEqual(
            AgentStatus.enabled.label,
            String(localized: "Running in the background", table: "Agent", bundle: .module)
        )
        XCTAssertEqual(
            AgentStatus.requiresApproval.label,
            String(localized: "Waiting for your approval", table: "Agent", bundle: .module)
        )
        XCTAssertEqual(
            AgentStatus.notRegistered.label,
            String(localized: "Not started", table: "Agent", bundle: .module)
        )
        // A never-registered agent reports notFound, so it reads as not started.
        XCTAssertEqual(AgentStatus.notFound.label, AgentStatus.notRegistered.label)
        XCTAssertEqual(
            AgentStatus.enabled.detail,
            String(
                localized: "Max starts at login and keeps working when the window is closed.", table: "Agent",
                bundle: .module
            )
        )
        XCTAssertEqual(
            AgentStatus.requiresApproval.detail,
            String(
                localized: "Allow Max in System Settings → General → Login Items.", table: "Agent",
                bundle: .module
            )
        )
        XCTAssertEqual(
            AgentStatus.notRegistered.detail,
            String(localized: "Max only works while the app is open.", table: "Agent", bundle: .module)
        )
        XCTAssertEqual(AgentStatus.notFound.detail, AgentStatus.notRegistered.detail)
    }

    /// The English copy, pinned in en_US so a catalog edit cannot drift it.
    func testEnglishCopyIsPinned() {
        XCTAssertEqual(english("Running in the background", table: "Agent"), "Running in the background")
        XCTAssertEqual(english("Waiting for your approval", table: "Agent"), "Waiting for your approval")
        XCTAssertEqual(english("Not started", table: "Agent"), "Not started")
    }

    private func english(_ key: String.LocalizationValue, table: String) -> String {
        String(
            localized: LocalizedStringResource(
                key, table: table, locale: Locale(identifier: "en_US"), bundle: .module
            )
        )
    }
}
