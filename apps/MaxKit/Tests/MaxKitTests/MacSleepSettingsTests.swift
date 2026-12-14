import Foundation
import XCTest
@testable import MaxKit

#if os(macOS)
/// The Setup → Power row: which power settings make the Mac unreachable
/// while the owner is away, and what the row says about them.
final class MacSleepSettingsTests: XCTestCase {
    private let english = Locale(identifier: "en")
    private let turkish = Locale(identifier: "tr")

    /// `pmset -g custom` on a laptop, as it prints it: one block per power
    /// source, the value in minutes, and "Sleep On Power Button" beside it.
    private let laptopOutput = """
        Battery Power:
         Sleep On Power Button 1
         lowpowermode         1
         hibernatemode        3
         displaysleep         2
         sleep                1
        AC Power:
         Sleep On Power Button 1
         lowpowermode         0
         hibernatemode        3
         displaysleep         10
         sleep                SLEEP_ON_POWER
        """

    private func laptop(acSleep: String) -> String {
        laptopOutput.replacingOccurrences(of: "SLEEP_ON_POWER", with: acSleep)
    }

    // MARK: - Reading pmset

    func testThePowerSourceValueIsTheSleepSettingThatMatters() {
        XCTAssertEqual(acSleepMinutes(pmsetCustomOutput: laptop(acSleep: "0")), 0)
        XCTAssertEqual(acSleepMinutes(pmsetCustomOutput: laptop(acSleep: "15")), 15)
        // The battery value is not the one the phone sees: on power the Mac
        // follows the AC block.
        XCTAssertEqual(acSleepMinutes(pmsetCustomOutput: laptop(acSleep: "20")), 20)
    }

    /// A desktop Mac has no battery, so pmset prints one live list instead
    /// of blocks; the row reads the same setting from it.
    func testADesktopLiveListIsReadToo() {
        let desktop = """
            System-wide power settings:
            Currently in use:
             standby              1
             Sleep On Power Button 1
             displaysleep         10
             sleep                3
             hibernatemode        3
            """
        XCTAssertEqual(acSleepMinutes(pmsetCustomOutput: desktop), 3)
    }

    /// "Sleep On Power Button" is another setting; only "sleep" is read.
    func testTheOtherSleepSettingsAreNotMistakenForIt() {
        XCTAssertNil(acSleepMinutes(pmsetCustomOutput: "AC Power:\n Sleep On Power Button 1\n"))
    }

    func testOutputWithNoSleepSettingIsUnreadable() {
        XCTAssertNil(acSleepMinutes(pmsetCustomOutput: ""))
        XCTAssertNil(acSleepMinutes(pmsetCustomOutput: "AC Power:\n displaysleep  10\n"))
        XCTAssertNil(acSleepMinutes(pmsetCustomOutput: "AC Power:\n sleep  soon\n"))
    }

    func testTheMinutesBecomeTheSleepSetting() {
        XCTAssertEqual(macSleepSetting(acSleepMinutes: 0), .staysAwake)
        XCTAssertEqual(macSleepSetting(acSleepMinutes: 15), .sleepsAfter(minutes: 15))
        XCTAssertEqual(macSleepSetting(acSleepMinutes: nil), .unreadable)
    }

    // MARK: - The row

    func testARowThatSleepsOffersTheWayToSettings() {
        let copy = macSleepRowCopy(setting: .sleepsAfter(minutes: 15), locale: english)

        XCTAssertEqual(copy.title, "Sleep when idle")
        XCTAssertTrue(copy.showsSettingsButton)
        XCTAssertTrue(copy.detail.contains("goes to sleep"), copy.detail)
        XCTAssertTrue(copy.detail.contains("can’t reach it"), copy.detail)
    }

    func testARowThatStaysAwakeOffersNothing() {
        let copy = macSleepRowCopy(setting: .staysAwake, locale: english)

        XCTAssertFalse(copy.showsSettingsButton)
        XCTAssertTrue(copy.detail.contains("never sleeps"), copy.detail)
    }

    /// A setting Max could not read is still actionable: the owner checks
    /// the pane, so the row keeps the button.
    func testAnUnreadableRowStillOpensSettings() {
        let copy = macSleepRowCopy(setting: .unreadable, locale: english)

        XCTAssertTrue(copy.showsSettingsButton)
        XCTAssertTrue(copy.detail.contains("couldn’t read"), copy.detail)
    }

    func testTheTurkishRowSaysTheSame() {
        let copy = macSleepRowCopy(setting: .sleepsAfter(minutes: 15), locale: turkish)

        XCTAssertEqual(copy.title, "Boştayken uyku")
        XCTAssertTrue(copy.detail.contains("uyuyor"), copy.detail)
        XCTAssertTrue(copy.detail.contains("Sistem Ayarları’nda bunu kapat."), copy.detail)
    }

    func testThePowerPaneIsTheBatteryExtension() {
        XCTAssertEqual(
            macPowerSettingsURL?.absoluteString,
            "x-apple.systempreferences:com.apple.Battery-Settings.extension"
        )
    }
}
#endif
