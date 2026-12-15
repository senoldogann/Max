import Foundation
import XCTest
@testable import MaxKit

/// The iPhone settings pages' pure parts: the Devices subtitles worded from
/// the phone's side, and the grouped tokens' contrast.
final class SettingsDesignTests: XCTestCase {

    private let english = Locale(identifier: "en_US")
    private let turkish = Locale(identifier: "tr")
    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Helsinki") ?? .current
        return calendar
    }

    // MARK: - Device subtitles

    func testMacRowNamesTheMacMaxRunsOnNeverThisMac() throws {
        let device = Device(
            id: 1, name: "MacBook", kind: .local, createdAt: "2026-12-09T10:00:00+00:00",
            lastSeenAt: "2026-12-10T11:55:00+02:00", current: false
        )
        let now = try isoDate("2026-12-10T12:00:00+02:00")
        XCTAssertEqual(subtitle(device, now: now, locale: english), "The Mac running Max")
        XCTAssertEqual(subtitle(device, now: now, locale: turkish), "Max’in çalıştığı Mac")
    }

    func testCurrentPairedDeviceIsThisIPhone() throws {
        let device = Device(
            id: 7, name: "iPhone 17 Pro", kind: .paired, createdAt: "2026-12-10T09:00:00+00:00",
            lastSeenAt: "2026-12-10T11:59:50+02:00", current: true
        )
        let now = try isoDate("2026-12-10T12:00:00+02:00")
        XCTAssertEqual(subtitle(device, now: now, locale: english), "This iPhone")
        XCTAssertEqual(subtitle(device, now: now, locale: turkish), "Bu iPhone")
    }

    func testOtherPairedDeviceSaysWhenItWasLastSeen() throws {
        let device = Device(
            id: 8, name: "iPhone", kind: .paired, createdAt: "2026-12-10T09:00:00+00:00",
            lastSeenAt: "2026-12-10T11:56:00+02:00", current: false
        )
        let now = try isoDate("2026-12-10T12:00:00+02:00")
        XCTAssertEqual(subtitle(device, now: now, locale: english), "Last seen: 4 min ago")
        XCTAssertEqual(subtitle(device, now: now, locale: turkish), "Son görülme: 4 dk önce")
    }

    func testPairedDeviceNeverSeenSaysSo() throws {
        let device = Device(
            id: 9, name: "iPhone", kind: .paired, createdAt: "2026-12-10T09:00:00+00:00",
            lastSeenAt: nil, current: false
        )
        let now = try isoDate("2026-12-10T12:00:00+02:00")
        XCTAssertEqual(subtitle(device, now: now, locale: english), "Never seen")
    }

    // MARK: - Grouped tokens

    /// Words the owner reads on a grouped card or page clear 4.5:1 in both
    /// appearances; that is why `destructiveText` exists next to `destructive`.
    func testTextOnGroupedSurfacesClearsAA() {
        let grounds: [MaxTheme.ColorToken] = [.groupedSurface, .groupedBackground]
        let texts: [MaxTheme.ColorToken] = [.textPrimary, .textSecondary, .destructiveText]
        for ground in grounds {
            for text in texts {
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(text.pair.light, ground.pair.light), 4.5,
                    "\(text) on \(ground), light"
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(text.pair.dark, ground.pair.dark), 4.5,
                    "\(text) on \(ground), dark"
                )
            }
        }
    }

    /// A status dot is read at a glance, so every dot token clears 3:1
    /// against the screen background and the card surface in both
    /// appearances; that is why `statusAmber` and the light `statusGreen`
    /// are darkened.
    func testStatusDotsClearThreeToOne() {
        let grounds: [MaxTheme.ColorToken] = [.background, .surface]
        let dots: [MaxTheme.ColorToken] = [
            .statusGreen, .statusBlue, .statusAmber, .destructive,
        ]
        for ground in grounds {
            for dot in dots {
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(dot.pair.light, ground.pair.light), 3,
                    "\(dot) on \(ground), light"
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(dot.pair.dark, ground.pair.dark), 3,
                    "\(dot) on \(ground), dark"
                )
            }
        }
    }

    /// The Mac sweep's words (task 668): `textSecondary` and
    /// `destructiveText` clear AA on the Mac surfaces in both
    /// appearances, where `destructive` and the dot tokens do not.
    func testMacSweepTextClearsAA() {
        let grounds: [MaxTheme.ColorToken] = [.background, .surface, .surfaceMuted]
        let texts: [MaxTheme.ColorToken] = [.textSecondary, .destructiveText]
        for ground in grounds {
            for text in texts {
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(text.pair.light, ground.pair.light), 4.5,
                    "\(text) on \(ground), light"
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(text.pair.dark, ground.pair.dark), 4.5,
                    "\(text) on \(ground), dark"
                )
            }
        }
        XCTAssertLessThan(MaxTheme.Spacing.captionIconSize, MaxTheme.Spacing.smallIconSize)
        XCTAssertLessThan(MaxTheme.Spacing.smallIconSize, MaxTheme.Spacing.tileIconSize)
        XCTAssertLessThan(MaxTheme.Spacing.tileIconSize, MaxTheme.Spacing.cardArrowIconSize)
        XCTAssertLessThan(MaxTheme.Spacing.cardArrowIconSize, MaxTheme.Spacing.rowIconSize)
    }

    /// Cards stand off their page in both appearances: lighter than the page
    /// in dark mode, not darker.
    func testGroupedCardIsLighterThanItsPage() {
        let surface = MaxTheme.ColorToken.groupedSurface.pair
        let page = MaxTheme.ColorToken.groupedBackground.pair
        XCTAssertGreaterThan(MaxContrast.ratio(surface.dark, "#000000"), MaxContrast.ratio(page.dark, "#000000"))
        XCTAssertGreaterThan(MaxContrast.ratio(surface.light, "#000000"), MaxContrast.ratio(page.light, "#000000"))
    }

    private func subtitle(_ device: Device, now: Date, locale: Locale) -> String {
        phoneDeviceSubtitle(for: device, now: now, calendar: calendar, locale: locale)
    }
}
