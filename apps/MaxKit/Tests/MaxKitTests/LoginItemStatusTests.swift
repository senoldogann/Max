import Foundation
import XCTest
@testable import MaxKit

/// The pure mapping from `SMAppService.Status` raw values to the login item
/// status the Setup checklist's "Open Max at login" switch shows.
final class LoginItemStatusTests: XCTestCase {

    func testEverySMAppServiceStatusMaps() {
        // Apple's raw values: notRegistered, enabled, requiresApproval, notFound.
        XCTAssertEqual(loginItemStatus(rawValue: 0), .notRegistered)
        XCTAssertEqual(loginItemStatus(rawValue: 1), .enabled)
        XCTAssertEqual(loginItemStatus(rawValue: 2), .requiresApproval)
        XCTAssertEqual(loginItemStatus(rawValue: 3), .notFound)
    }

    func testAnUnknownStatusReadsAsNotFound() {
        XCTAssertEqual(loginItemStatus(rawValue: 4), .notFound)
        XCTAssertEqual(loginItemStatus(rawValue: -1), .notFound)
    }

    /// The switch is on while macOS has Max opening at login, including the
    /// wait for the owner's approval; off when it has Max off.
    func testTheSwitchIsOnOnlyWhileMacOSHasMaxOpeningAtLogin() {
        XCTAssertTrue(LoginItemStatus.enabled.isOn)
        XCTAssertTrue(LoginItemStatus.requiresApproval.isOn)
        XCTAssertFalse(LoginItemStatus.notRegistered.isOn)
        XCTAssertFalse(LoginItemStatus.notFound.isOn)
    }

    func testOnlyNotRegisteredCanRegisterAgain() {
        XCTAssertTrue(LoginItemStatus.notRegistered.canRegister)
        XCTAssertTrue(LoginItemStatus.notFound.canRegister)
        XCTAssertFalse(LoginItemStatus.enabled.canRegister)
        XCTAssertFalse(LoginItemStatus.requiresApproval.canRegister)
    }

    func testOnlyRequiresApprovalNeedsTheLoginItemsPane() {
        XCTAssertTrue(LoginItemStatus.requiresApproval.needsApproval)
        XCTAssertFalse(LoginItemStatus.enabled.needsApproval)
        XCTAssertFalse(LoginItemStatus.notRegistered.needsApproval)
        XCTAssertFalse(LoginItemStatus.notFound.needsApproval)
    }

    /// On by default: the first launch registers the app itself, and only
    /// while macOS has it off, so an owner who turned it off is not fought.
    func testMaxRegistersItselfOnlyOnTheFirstLaunch() {
        XCTAssertTrue(
            loginItemRegistersOnLaunch(firstLaunch: true, status: .notRegistered)
        )
        XCTAssertTrue(loginItemRegistersOnLaunch(firstLaunch: true, status: .notFound))
        XCTAssertFalse(loginItemRegistersOnLaunch(firstLaunch: true, status: .enabled))
        XCTAssertFalse(
            loginItemRegistersOnLaunch(firstLaunch: true, status: .requiresApproval)
        )
        for status in [
            LoginItemStatus.enabled, .requiresApproval, .notRegistered, .notFound,
        ] {
            XCTAssertFalse(
                loginItemRegistersOnLaunch(firstLaunch: false, status: status),
                "a later launch never registers \(status) again"
            )
        }
    }

    func testLabelsAndDetailsComeFromTheCatalog() {
        XCTAssertEqual(
            LoginItemStatus.enabled.label,
            String(localized: "Opens at login", bundle: .module)
        )
        XCTAssertEqual(
            LoginItemStatus.requiresApproval.label,
            String(localized: "Waiting for your approval", bundle: .module)
        )
        XCTAssertEqual(
            LoginItemStatus.notRegistered.label,
            String(localized: "Off", bundle: .module)
        )
        // An item macOS has no record of reads as not registered.
        XCTAssertEqual(LoginItemStatus.notFound.label, LoginItemStatus.notRegistered.label)
        XCTAssertEqual(
            LoginItemStatus.enabled.detail,
            String(
                localized:
                    "Max comes back by itself after a restart, with its menu bar item, approvals and pairing.",
                bundle: .module
            )
        )
        XCTAssertEqual(
            LoginItemStatus.requiresApproval.detail,
            String(
                localized: "Allow Max in System Settings → General → Login Items.",
                bundle: .module
            )
        )
        XCTAssertEqual(
            LoginItemStatus.notRegistered.detail,
            String(localized: "Max opens only when you open it.", bundle: .module)
        )
        XCTAssertEqual(LoginItemStatus.notFound.detail, LoginItemStatus.notRegistered.detail)
    }

    /// The English copy, pinned in en_US so a catalog edit cannot drift it.
    func testEnglishCopyIsPinned() {
        XCTAssertEqual(english("Opens at login"), "Opens at login")
        XCTAssertEqual(english("Waiting for your approval"), "Waiting for your approval")
        XCTAssertEqual(english("Off"), "Off")
        XCTAssertEqual(
            english("Max opens only when you open it."), "Max opens only when you open it."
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
