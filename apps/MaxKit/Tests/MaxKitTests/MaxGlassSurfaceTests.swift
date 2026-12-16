import XCTest
@testable import MaxKit

/// The floating controls' glass (`docs/design.md`): glass by default, the
/// opaque raised surface while Reduce Transparency or Increase Contrast
/// is on, so text and icons keep the contrast the tokens were chosen for.
final class MaxGlassSurfaceTests: XCTestCase {

    func testGlassByDefault() {
        XCTAssertTrue(
            MaxGlassDecision.usesGlass(reduceTransparency: false, increaseContrast: false)
        )
    }

    func testReduceTransparencyFallsBackToTheOpaqueSurface() {
        XCTAssertFalse(
            MaxGlassDecision.usesGlass(reduceTransparency: true, increaseContrast: false)
        )
    }

    func testIncreaseContrastFallsBackToTheOpaqueSurface() {
        XCTAssertFalse(
            MaxGlassDecision.usesGlass(reduceTransparency: false, increaseContrast: true)
        )
    }

    func testBothTogetherFallBackToTheOpaqueSurface() {
        XCTAssertFalse(
            MaxGlassDecision.usesGlass(reduceTransparency: true, increaseContrast: true)
        )
    }
}
