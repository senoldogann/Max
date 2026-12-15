import Foundation
@testable import MaxKit
import XCTest

final class BrowserTeachTests: XCTestCase {
    /// Task 551: a lesson name is compatible with the existing recipe store,
    /// never a file path or a command.
    func testLessonNameUsesTheSameNarrowAlphabetAsSavedActions() {
        for name in ["check-stock", "weather_2", "0"] {
            XCTAssertTrue(browserTeachNameIsValid(name))
        }
        for name in ["", "-leading", "../check", "Review Draft", String(repeating: "a", count: 49)] {
            XCTAssertFalse(browserTeachNameIsValid(name))
        }
    }

    func testPairedPhoneCanDecodeStatusWithoutAnOwnerSessionIDOrReview() throws {
        let wire = Data(#"{"phase":"recording","lesson_id":null,"steps":2,"issue":null,"review":[]}"#.utf8)
        let state = try JSONDecoder().decode(BrowserTeachState.self, from: wire)
        XCTAssertEqual(state.phase, .recording)
        XCTAssertNil(state.lessonID)
        XCTAssertTrue(state.review.isEmpty)
        XCTAssertEqual(state.steps, 2)
    }
}
