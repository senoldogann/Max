import XCTest

@testable import MaxKit

@MainActor
final class LiveViewVisibilityTests: XCTestCase {

    /// The card and the sheet over it count separately: the mark clears
    /// only when the last live view leaves, and an extra disappear
    /// never takes the count below zero.
    func testCountHoldsUntilTheLastViewLeaves() {
        let visibility = LiveViewVisibility()
        XCTAssertFalse(visibility.isVisible)

        visibility.viewAppeared()
        visibility.viewAppeared()
        XCTAssertTrue(visibility.isVisible)

        visibility.viewDisappeared()
        XCTAssertTrue(visibility.isVisible)

        visibility.viewDisappeared()
        XCTAssertFalse(visibility.isVisible)

        visibility.viewDisappeared()
        XCTAssertEqual(visibility.visibleCount, 0)
    }
}
