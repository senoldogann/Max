import XCTest
@testable import MaxKit

/// The run status line's shimmer (task 902): it sweeps only while a
/// run is active and Reduce Motion is off, and its words clear 4.5:1
/// on the glass in both appearances — white in dark, the on-glass
/// `textPrimary` ink in light, where white on the light surface
/// would be 1:1.
final class RunStatusTextTests: XCTestCase {

    func testSweepRunsOnlyForAnActiveRunWithoutReduceMotion() {
        XCTAssertTrue(RunStatusShimmer.animates(isRunActive: true, reduceMotion: false))
        XCTAssertFalse(RunStatusShimmer.animates(isRunActive: true, reduceMotion: true))
        XCTAssertFalse(RunStatusShimmer.animates(isRunActive: false, reduceMotion: false))
        XCTAssertFalse(RunStatusShimmer.animates(isRunActive: false, reduceMotion: true))
    }

    func testBaseIsDimmedOnlyWhileTheSweepPasses() {
        XCTAssertLessThan(RunStatusShimmer.baseOpacity(animates: true), 1)
        XCTAssertEqual(RunStatusShimmer.baseOpacity(animates: false), 1)
    }

    /// White in dark; in light the on-glass ink, because white text
    /// on the light `surface` under the glass cannot read at all.
    func testWordsAreWhiteInDarkAndOnGlassInkInLight() {
        XCTAssertEqual(
            RunStatusShimmer.colorPair.dark, MaxTheme.ColorToken.cardText.pair.dark)
        XCTAssertEqual(
            RunStatusShimmer.colorPair.light, MaxTheme.ColorToken.textPrimary.pair.light)
        XCTAssertLessThan(
            MaxContrast.ratio("#FFFFFF", MaxTheme.ColorToken.surface.pair.light), 4.5)
    }

    func testWordsClearContrastOnTheGlassInBothAppearances() {
        let pair = RunStatusShimmer.colorPair
        for (words, surface, background) in [
            (pair.light, MaxTheme.ColorToken.surface.pair.light,
             MaxTheme.ColorToken.background.pair.light),
            (pair.dark, MaxTheme.ColorToken.surface.pair.dark,
             MaxTheme.ColorToken.background.pair.dark),
        ] {
            XCTAssertGreaterThanOrEqual(MaxContrast.ratio(words, surface), 4.5)
            XCTAssertGreaterThanOrEqual(MaxContrast.ratio(words, background), 4.5)
        }
    }
}
