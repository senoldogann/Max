import Foundation
import XCTest
@testable import MaxKit

/// The Allow rule's unknown categories: an action this app does not know
/// decodes and round-trips, and the card explains instead of offering Allow.
final class ApprovalAllowRuleTests: ApprovalTestCase {

    /// An unknown category from a newer engine decodes over REST instead
    /// of dropping the whole approvals list, and round-trips unchanged.
    func testUnknownCategoryDecodesFromRESTAndRoundTrips() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a9","run_id":"r1","tool":"teleport","category":"teleport","summary":"Teleport","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(approval.category, .unknown(raw: "teleport"))
        XCTAssertTrue(approval.category.isUnknown)
        XCTAssertEqual(approval.category.rawValue, "teleport")

        let decoded = try JSONDecoder().decode(
            Approval.self, from: JSONEncoder().encode(approval)
        )
        XCTAssertEqual(decoded.category, .unknown(raw: "teleport"))
    }

    /// An unknown value in the array decodes as `.unknown` and round-trips,
    /// instead of dropping the whole approvals list.
    func testUnknownCategoryInTheArrayDecodesAndRoundTrips() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a7","run_id":"r1","tool":"teleport","category":"send","categories":["desktop_control","teleport","send"],"summary":"Send","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(
            approval.categories, [.desktopControl, .unknown(raw: "teleport"), .send]
        )
        let decoded = try JSONDecoder().decode(
            Approval.self, from: JSONEncoder().encode(approval)
        )
        XCTAssertEqual(decoded.categories, approval.categories)
    }

    /// The unknown-category note's English and Turkish copy, resolved from
    /// the catalog: the card shows this line instead of offering Allow.
    func testUnknownCategoryNote() {
        let key: String.LocalizationValue =
            "Max asks about an action this app does not know yet; update this app to allow it."
        XCTAssertEqual(
            englishString(key),
            "Max asks about an action this app does not know yet; update this app to allow it."
        )
        let turkish = String(localized: LocalizedStringResource(
            key, locale: Locale(identifier: "tr"), bundle: .module
        ))
        XCTAssertEqual(
            turkish,
            "Max, bu uygulamanın henüz bilmediği bir işlem için onay istiyor; izin vermek için bu uygulamayı güncelle."
        )
    }
}
