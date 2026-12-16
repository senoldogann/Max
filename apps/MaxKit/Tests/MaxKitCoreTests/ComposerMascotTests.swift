import MaxKitCore
import XCTest

final class ComposerMascotTests: XCTestCase {
    func testModeResolutionPriority() {
        XCTAssertEqual(
            resolveComposerMascotMode(isRunning: false, isComposerFocused: false, isBehindDrawer: false, isReadOnly: false),
            .hidden
        )
        XCTAssertEqual(
            resolveComposerMascotMode(isRunning: false, isComposerFocused: true, isBehindDrawer: false, isReadOnly: false),
            .peeking
        )
        XCTAssertEqual(
            resolveComposerMascotMode(isRunning: true, isComposerFocused: false, isBehindDrawer: false, isReadOnly: false),
            .patrolling
        )
        XCTAssertEqual(
            resolveComposerMascotMode(isRunning: true, isComposerFocused: true, isBehindDrawer: false, isReadOnly: false),
            .patrolling
        )
        XCTAssertEqual(
            resolveComposerMascotMode(isRunning: true, isComposerFocused: true, isBehindDrawer: true, isReadOnly: false),
            .hidden
        )
        XCTAssertEqual(
            resolveComposerMascotMode(isRunning: true, isComposerFocused: true, isBehindDrawer: false, isReadOnly: true),
            .hidden
        )
    }

    func testPatrolLegStaysInBoundsAndTravelsMeaningfully() {
        let samples = stride(from: 0.0, through: 1.0, by: 0.1)
        for start in [0.08, 0.25, 0.5, 0.75, 0.92] {
            for uPos in samples {
                let leg = nextComposerPatrolLeg(from: start, unitSamplePosition: uPos, unitSamplePause: 0.5)
                XCTAssertGreaterThanOrEqual(leg.targetFraction, 0.08)
                XCTAssertLessThanOrEqual(leg.targetFraction, 0.92)
                XCTAssertGreaterThanOrEqual(abs(leg.targetFraction - start), 0.24 - 0.001)
                XCTAssertEqual(leg.facingRight, leg.targetFraction >= start)
                XCTAssertGreaterThanOrEqual(leg.travelSeconds, 1.1)
                XCTAssertLessThanOrEqual(leg.travelSeconds, 4.2)
                XCTAssertEqual(leg.pauseSeconds, 2.1, accuracy: 0.001)
            }
        }
    }

    func testPeekFractionGlidesWithDraftLength() {
        XCTAssertEqual(composerPeekFraction(draftLength: 0), 0.16, accuracy: 0.001)
        XCTAssertEqual(composerPeekFraction(draftLength: -5), 0.16, accuracy: 0.001)
        XCTAssertGreaterThan(composerPeekFraction(draftLength: 30), composerPeekFraction(draftLength: 5))
        XCTAssertEqual(composerPeekFraction(draftLength: 80), 0.78, accuracy: 0.001)
        XCTAssertEqual(composerPeekFraction(draftLength: 500), 0.78, accuracy: 0.001)
    }
}
