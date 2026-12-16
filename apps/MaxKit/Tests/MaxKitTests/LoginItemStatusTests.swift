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

    private final class FakeFlag: LoginItemLaunchFlag {
        var isSet = false
        func set() { isSet = true }
    }

    /// Runs one launch against a fake flag and a fake system whose status
    /// starts at `initial` and becomes `afterRegister` once registered.
    private func launch(
        flag: FakeFlag, initial: LoginItemStatus, afterRegister: LoginItemStatus
    ) -> (registerCalls: Int, status: LoginItemStatus) {
        var status = initial
        var calls = 0
        runLoginItemFirstLaunch(
            flag: flag,
            readStatus: { status },
            register: {
                calls += 1
                status = afterRegister
            }
        )
        return (calls, status)
    }

    /// Already on at the first launch (added by hand, or waiting for
    /// approval): nothing to register, yet the flag is written, so turning it
    /// off later is not undone at the next launch.
    func testAnItemAlreadyOnAtFirstLaunchWritesTheFlagWithoutRegistering() {
        for status in [LoginItemStatus.enabled, .requiresApproval] {
            let flag = FakeFlag()
            let first = launch(flag: flag, initial: status, afterRegister: status)
            XCTAssertEqual(first.registerCalls, 0)
            XCTAssertTrue(flag.isSet, "\(status) at first launch spends the first launch")
            // The owner turns it off; the next launch leaves it alone.
            let second = launch(flag: flag, initial: .notRegistered, afterRegister: .enabled)
            XCTAssertEqual(second.registerCalls, 0)
            XCTAssertEqual(second.status, .notRegistered)
        }
    }

    func testASuccessfulFirstRegistrationWritesTheFlag() {
        let flag = FakeFlag()
        let result = launch(flag: flag, initial: .notRegistered, afterRegister: .enabled)
        XCTAssertEqual(result.registerCalls, 1)
        XCTAssertTrue(flag.isSet)
        let approval = FakeFlag()
        _ = launch(flag: approval, initial: .notFound, afterRegister: .requiresApproval)
        XCTAssertTrue(approval.isSet, "waiting for approval reads on")
    }

    /// A failed first attempt (status still off after register) leaves the
    /// flag unset, so the next launch tries again.
    func testAFailedFirstRegistrationIsRetriedAtTheNextLaunch() {
        let flag = FakeFlag()
        let failed = launch(flag: flag, initial: .notRegistered, afterRegister: .notRegistered)
        XCTAssertEqual(failed.registerCalls, 1)
        XCTAssertFalse(flag.isSet)
        let retry = launch(flag: flag, initial: .notRegistered, afterRegister: .enabled)
        XCTAssertEqual(retry.registerCalls, 1)
        XCTAssertTrue(flag.isSet)
    }

    func testLabelsAndDetailsComeFromTheCatalog() {
        XCTAssertEqual(
            LoginItemStatus.enabled.label,
            String(localized: "Opens at login", table: "Agent", bundle: .module)
        )
        XCTAssertEqual(
            LoginItemStatus.requiresApproval.label,
            String(localized: "Waiting for your approval", table: "Agent", bundle: .module)
        )
        XCTAssertEqual(
            LoginItemStatus.notRegistered.label,
            String(localized: "Off", table: "Agent", bundle: .module)
        )
        // An item macOS has no record of reads as not registered.
        XCTAssertEqual(LoginItemStatus.notFound.label, LoginItemStatus.notRegistered.label)
        XCTAssertEqual(
            LoginItemStatus.enabled.detail,
            String(
                localized:
                    "Max comes back by itself after a restart, with its menu bar item, approvals and pairing.", table: "Agent",
                bundle: .module
            )
        )
        XCTAssertEqual(
            LoginItemStatus.requiresApproval.detail,
            String(
                localized: "Allow Max in System Settings → General → Login Items.", table: "Agent",
                bundle: .module
            )
        )
        XCTAssertEqual(
            LoginItemStatus.notRegistered.detail,
            String(localized: "Max opens only when you open it.", table: "Agent", bundle: .module)
        )
        XCTAssertEqual(LoginItemStatus.notFound.detail, LoginItemStatus.notRegistered.detail)
    }

    /// The English copy, pinned in en_US so a catalog edit cannot drift it.
    func testEnglishCopyIsPinned() {
        XCTAssertEqual(english("Opens at login", table: "Agent"), "Opens at login")
        XCTAssertEqual(english("Waiting for your approval", table: "Agent"), "Waiting for your approval")
        XCTAssertEqual(english("Off", table: "Agent"), "Off")
        XCTAssertEqual(
            english("Max opens only when you open it.", table: "Agent"), "Max opens only when you open it."
        )
    }

    private func english(_ key: String.LocalizationValue, table: String) -> String {
        String(
            localized: LocalizedStringResource(
                key, table: table, locale: Locale(identifier: "en_US"), bundle: .module
            )
        )
    }
}
