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
        XCTAssertFalse(AgentStatus.notFound.canRegister)
    }

    func testLabelsAndDetailsComeFromTheCatalog() {
        XCTAssertEqual(
            AgentStatus.enabled.label,
            String(localized: "Running in the background", bundle: .module)
        )
        XCTAssertEqual(
            AgentStatus.requiresApproval.label,
            String(localized: "Waiting for your approval", bundle: .module)
        )
        XCTAssertEqual(
            AgentStatus.notRegistered.label,
            String(localized: "Not started", bundle: .module)
        )
        XCTAssertEqual(
            AgentStatus.notFound.label,
            String(localized: "Not found in this copy of Max", bundle: .module)
        )
        XCTAssertEqual(
            AgentStatus.enabled.detail,
            String(
                localized: "Max starts at login and keeps working when the window is closed.",
                bundle: .module
            )
        )
        XCTAssertEqual(
            AgentStatus.requiresApproval.detail,
            String(
                localized: "Allow Max in System Settings → General → Login Items.",
                bundle: .module
            )
        )
        XCTAssertEqual(
            AgentStatus.notRegistered.detail,
            String(localized: "Max only works while the app is open.", bundle: .module)
        )
        XCTAssertEqual(
            AgentStatus.notFound.detail,
            String(
                localized: "This copy of Max has no background agent to register.",
                bundle: .module
            )
        )
    }

    /// The English copy, pinned in en_US so a catalog edit cannot drift it.
    func testEnglishCopyIsPinned() {
        XCTAssertEqual(english("Running in the background"), "Running in the background")
        XCTAssertEqual(english("Waiting for your approval"), "Waiting for your approval")
        XCTAssertEqual(english("Not started"), "Not started")
        XCTAssertEqual(
            english("Not found in this copy of Max"), "Not found in this copy of Max"
        )
    }

    private func english(_ key: String.LocalizationValue) -> String {
        String(
            localized: LocalizedStringResource(
                key, locale: Locale(identifier: "en_US"), bundle: .module
            )
        )
    }
}
