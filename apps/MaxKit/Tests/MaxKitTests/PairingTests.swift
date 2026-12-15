import Foundation
import XCTest
@testable import MaxKit

/// The pairing contract's pure logic: decoding, the QR payload, the
/// countdown and the device rows.
final class PairingTests: XCTestCase {

    private let english = Locale(identifier: "en_US")
    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Helsinki") ?? .current
        return calendar
    }

    // MARK: - Decoding

    func testPairingCodeDecodesWithAndWithoutURL() throws {
        let withURL = try JSONDecoder().decode(
            PairingCode.self,
            from: Data(
                #"""
                {"code":"abc-123","expires_at":"2026-12-10T10:30:00+00:00",
                 "url":"https://mac.tail1234.ts.net"}
                """#.utf8
            )
        )
        XCTAssertEqual(withURL.code, "abc-123")
        XCTAssertEqual(withURL.expiresAt, "2026-12-10T10:30:00+00:00")
        XCTAssertEqual(withURL.url, "https://mac.tail1234.ts.net")

        let withoutURL = try JSONDecoder().decode(
            PairingCode.self,
            from: Data(
                #"{"code":"abc-123","expires_at":"2026-12-10T10:30:00+00:00","url":null}"#.utf8
            )
        )
        XCTAssertNil(withoutURL.url)
    }

    func testPendingDeviceDecodes() throws {
        let pending = try JSONDecoder().decode(
            [PendingDevice].self,
            from: Data(
                #"""
                [{"id":7,"name":"Owner's iPhone",
                  "tailscale_login":"owner@example.com",
                  "created_at":"2026-12-10T10:29:00+00:00",
                  "expires_at":"2026-12-10T10:31:00.250000+00:00",
                  "proof_key":true}]
                """#.utf8
            )
        )
        XCTAssertEqual(pending.count, 1)
        XCTAssertEqual(pending[0].id, 7)
        XCTAssertEqual(pending[0].name, "Owner's iPhone")
        XCTAssertEqual(pending[0].tailscaleLogin, "owner@example.com")
        XCTAssertEqual(pending[0].createdAt, "2026-12-10T10:29:00+00:00")
        XCTAssertEqual(pending[0].expiresAt.timeIntervalSince1970, 1_796_898_660.25, accuracy: 0.001)
        XCTAssertTrue(pending[0].proofKey)
    }

    func testPendingDeviceWithoutAProofKeyReadsAsCannotApprove() throws {
        let pending = try JSONDecoder().decode(
            [PendingDevice].self,
            from: Data(
                #"""
                [{"id":7,"name":"Owner's iPhone",
                  "tailscale_login":null,
                  "created_at":"2026-12-10T10:29:00+00:00",
                  "expires_at":"2026-12-10T10:31:00.250000+00:00"}]
                """#.utf8
            )
        )
        XCTAssertFalse(pending[0].proofKey)
    }

    func testPendingDeviceWithoutAReadableExpiryThrows() {
        for expiry in [#""#, #","expires_at":"soon""#] {
            let json = #"[{"id":7,"name":"iPhone","tailscale_login":null,"#
                + #""created_at":"2026-12-10T10:29:00+00:00""# + expiry + "}]"
            XCTAssertThrowsError(
                try JSONDecoder().decode([PendingDevice].self, from: Data(json.utf8))
            )
        }
    }

    func testDeviceDecodesAndAnUnknownKindStaysUnknown() throws {
        let devices = try JSONDecoder().decode(
            [Device].self,
            from: Data(
                #"""
                [{"id":1,"name":"This Mac","kind":"local",
                  "created_at":"2026-12-09T10:00:00+00:00",
                  "last_seen_at":null,"current":true},
                 {"id":7,"name":"iPhone","kind":"paired",
                  "created_at":"2026-12-10T10:29:00+00:00",
                  "last_seen_at":"2026-12-10T10:31:00+00:00","current":false}]
                """#.utf8
            )
        )
        XCTAssertEqual(devices.map(\.kind), [.local, .paired])
        XCTAssertNil(devices[0].lastSeenAt)
        XCTAssertTrue(devices[0].current)
        XCTAssertEqual(devices[1].lastSeenAt, "2026-12-10T10:31:00+00:00")
        // An older engine sends no proof_key: the device reads as
        // unable to approve, never as a decoding failure.
        XCTAssertFalse(devices[0].proofKey)
        XCTAssertFalse(devices[1].proofKey)

        let watch = try JSONDecoder().decode(
            Device.self,
            from: Data(
                #"""
                {"id":9,"name":"Watch","kind":"watch",
                 "created_at":"2026-12-10T10:29:00+00:00",
                 "last_seen_at":null,"current":false}
                """#.utf8
            )
        )
        XCTAssertEqual(watch.kind, .unknown("watch"))
    }

    // MARK: - QR payload

    func testPairingURLPercentEncodesURLAndCode() {
        XCTAssertEqual(
            pairingURL(url: "https://mac.tail1234.ts.net", code: "abc-123_X"),
            "max://pair?url=https%3A%2F%2Fmac.tail1234.ts.net&code=abc-123_X"
        )
        XCTAssertEqual(
            pairingURL(url: "https://mac.tail1234.ts.net:8443", code: "a+b/c="),
            "max://pair?url=https%3A%2F%2Fmac.tail1234.ts.net%3A8443&code=a%2Bb%2Fc%3D"
        )
    }

    func testPairingURLRejectsAnythingButHTTPSOnTailnet() {
        let rejected = [
            "http://mac.tail1234.ts.net",
            "https://example.com",
            "https://ts.net",
            "https://.ts.net",
            "https://mac.ts.net.evil.com",
            "https://user@mac.tail1234.ts.net",
            "not a url",
            "",
        ]
        for url in rejected {
            XCTAssertNil(pairingURL(url: url, code: "abc"), url)
        }
        XCTAssertNil(pairingURL(url: "https://mac.tail1234.ts.net", code: ""))
    }

    // MARK: - Countdown

    func testCountdownRoundsUpAndExpires() {
        let now = Date(timeIntervalSince1970: 1_000)
        XCTAssertEqual(
            pairingCountdownText(
                expiresAt: now.addingTimeInterval(300), now: now, locale: english
            ),
            String(format: catalog("Expires in %@", table: "Pairing"), "5:00")
        )
        XCTAssertEqual(
            pairingCountdownText(
                expiresAt: now.addingTimeInterval(271.2), now: now, locale: english
            ),
            String(format: catalog("Expires in %@", table: "Pairing"), "4:32")
        )
        XCTAssertEqual(
            pairingCountdownText(
                expiresAt: now.addingTimeInterval(0.4), now: now, locale: english
            ),
            String(format: catalog("Expires in %@", table: "Pairing"), "0:01")
        )
        XCTAssertEqual(
            pairingCountdownText(expiresAt: now, now: now, locale: english),
            catalog("Code expired", table: "Pairing")
        )
        XCTAssertEqual(
            pairingCountdownText(
                expiresAt: now.addingTimeInterval(-5), now: now, locale: english
            ),
            catalog("Code expired", table: "Pairing")
        )
    }

    func testCountdownEnglishCopyIsPinned() {
        let now = Date(timeIntervalSince1970: 1_000)
        XCTAssertEqual(
            pairingCountdownText(
                expiresAt: now.addingTimeInterval(65), now: now, locale: english
            ),
            "Expires in 1:05"
        )
        XCTAssertEqual(
            pairingCountdownText(expiresAt: now, now: now, locale: english),
            "Code expired"
        )
    }

    func testPairingCodeExpiryUsesTheWireTime() {
        let now = Date(timeIntervalSince1970: 1_000)
        let live = PairingCode(code: "a", expiresAt: "1970-01-01T00:21:40+00:00", url: nil)
        let dead = PairingCode(code: "a", expiresAt: "1970-01-01T00:16:40+00:00", url: nil)
        let undated = PairingCode(code: "a", expiresAt: "soon", url: nil)
        XCTAssertFalse(pairingCodeIsExpired(live, now: now))
        XCTAssertTrue(pairingCodeIsExpired(dead, now: now))
        XCTAssertTrue(pairingCodeIsExpired(undated, now: now))
    }

    // MARK: - Device rows

    func testLocalDeviceReadsThisMacAndCannotBeRevoked() throws {
        let now = try isoDate("2026-12-10T12:00:00+02:00")
        let device = Device(
            id: 1, name: "MacBook", kind: .local,
            createdAt: "2026-12-09T10:00:00+00:00", lastSeenAt: nil, current: true
        )
        let row = deviceRowPresentation(
            for: device, now: now, calendar: calendar, locale: english
        )
        XCTAssertEqual(row.nameText, "MacBook")
        XCTAssertTrue(row.isCurrent)
        XCTAssertEqual(
            row.subtitleText(thisDeviceText: "This device"),
            "This device · This Mac · Never seen"
        )
        XCTAssertEqual(row.kindText, catalog("This Mac", table: "Pairing"))
        XCTAssertEqual(row.kindText, "This Mac")
        XCTAssertEqual(row.lastSeenText, catalog("Never seen", table: "Pairing"))
        XCTAssertEqual(row.icon, .laptop)
        XCTAssertFalse(row.canRevoke)
    }

    func testPairedDeviceShowsRelativeLastSeenAndCanBeRevoked() throws {
        let now = try isoDate("2026-12-10T12:00:00+02:00")
        let device = Device(
            id: 7, name: "iPhone", kind: .paired,
            createdAt: "2026-12-10T09:00:00+00:00",
            lastSeenAt: "2026-12-10T11:55:00+02:00", current: false
        )
        let row = deviceRowPresentation(
            for: device, now: now, calendar: calendar, locale: english
        )
        XCTAssertEqual(row.nameText, "iPhone")
        XCTAssertFalse(row.isCurrent)
        XCTAssertEqual(
            row.subtitleText(thisDeviceText: "This device"),
            "Paired device · 5 min ago"
        )
        XCTAssertEqual(row.kindText, catalog("Paired device", table: "Pairing"))
        XCTAssertEqual(row.kindText, "Paired device")
        XCTAssertEqual(row.lastSeenText, "5 min ago")
        XCTAssertEqual(row.icon, .smartphone)
        XCTAssertTrue(row.canRevoke)
    }

    func testKeyedDeviceSaysItCanApprove() throws {
        let now = try isoDate("2026-12-10T12:00:00+02:00")
        let device = Device(
            id: 7, name: "iPhone", kind: .paired,
            createdAt: "2026-12-10T09:00:00+00:00",
            lastSeenAt: "2026-12-10T11:55:00+02:00", current: false, proofKey: true
        )
        let row = deviceRowPresentation(
            for: device, now: now, calendar: calendar, locale: english
        )
        XCTAssertTrue(row.canApprove)
        XCTAssertEqual(
            phoneDeviceSubtitle(for: device, now: now, calendar: calendar, locale: english),
            "Last seen: 5 min ago · Can approve"
        )
        XCTAssertEqual(
            phoneDeviceSubtitle(
                for: device, now: now, calendar: calendar,
                locale: Locale(identifier: "tr")
            ),
            "Son görülme: 5 dk önce · Onaylayabilir"
        )
    }

    func testDeviceRenameNameTrimsAndBounds() {
        XCTAssertEqual(deviceRenameName("  Senol iPhone  "), "Senol iPhone")
        XCTAssertNil(deviceRenameName(""))
        XCTAssertNil(deviceRenameName("   "))
        XCTAssertEqual(deviceRenameName(String(repeating: "x", count: 60))?.count, 60)
        XCTAssertNil(deviceRenameName(String(repeating: "x", count: 61)))
    }

    // MARK: - Catalog helpers

    /// The catalog's en_US value for one key, so the tests above compare
    /// against the catalog in whatever language this machine runs.
    private func catalog(_ key: String.LocalizationValue, table: String) -> String {
        String(
            localized: LocalizedStringResource(key, table: table, locale: english, bundle: .module)
        )
    }

}
