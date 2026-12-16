import MaxKitCore
import XCTest

final class ComposerMascotTests: XCTestCase {
    /// Task 898: hidden with an empty composer (which is also the
    /// state right after sending, since the send clears the draft),
    /// peeking while there is text, hidden again once it is cleared.
    func testModeFollowsTheDraftText() {
        XCTAssertEqual(
            resolveComposerMascotMode(draftText: "", isBehindDrawer: false, isReadOnly: false),
            .hidden
        )
        XCTAssertEqual(
            resolveComposerMascotMode(draftText: "   \n", isBehindDrawer: false, isReadOnly: false),
            .hidden
        )
        XCTAssertEqual(
            resolveComposerMascotMode(draftText: "h", isBehindDrawer: false, isReadOnly: false),
            .peeking
        )
        XCTAssertEqual(
            resolveComposerMascotMode(draftText: "hello Max", isBehindDrawer: false, isReadOnly: false),
            .peeking
        )
        XCTAssertEqual(
            resolveComposerMascotMode(draftText: "hello", isBehindDrawer: true, isReadOnly: false),
            .hidden
        )
        XCTAssertEqual(
            resolveComposerMascotMode(draftText: "hello", isBehindDrawer: false, isReadOnly: true),
            .hidden
        )
    }

    func testPeekFractionGlidesWithDraftLength() {
        XCTAssertEqual(composerPeekFraction(draftLength: 0), 0.16, accuracy: 0.001)
        XCTAssertEqual(composerPeekFraction(draftLength: -5), 0.16, accuracy: 0.001)
        XCTAssertGreaterThan(composerPeekFraction(draftLength: 30), composerPeekFraction(draftLength: 5))
        XCTAssertEqual(composerPeekFraction(draftLength: 80), 0.78, accuracy: 0.001)
        XCTAssertEqual(composerPeekFraction(draftLength: 500), 0.78, accuracy: 0.001)
    }
}
