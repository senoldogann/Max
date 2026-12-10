import XCTest
@testable import MaxKit

/// The sizes the reference sets for the main chrome and the drawer.
///
/// They are tokens, so a value that drifts is caught here and not only in the Simulator.
final class DrawerMetricsTests: XCTestCase {

    func testTheChromeCircleIsTheTouchTargetSize() {
        XCTAssertEqual(MaxTheme.Spacing.chromeButtonSize, 44)
        XCTAssertEqual(MaxTheme.Spacing.chromeButtonSize, MaxTheme.Spacing.minTouchTarget)
    }

    func testADrawerRowIsFortyPointsTall() {
        XCTAssertEqual(MaxTheme.Spacing.drawerRowHeight, 40)
        XCTAssertLessThan(MaxTheme.Spacing.drawerRowHeight, MaxTheme.Spacing.settingsRowHeight)
    }

    func testEveryDrawerLabelStartsAtTheSameInset() {
        let labelInset = MaxTheme.Spacing.screenMargin
            + MaxTheme.Spacing.drawerIconColumn
            + MaxTheme.Spacing.drawerRowSpacing
        XCTAssertEqual(labelInset, 56)
        XCTAssertGreaterThanOrEqual(MaxTheme.Spacing.drawerIconColumn, MaxTheme.Spacing.rowIconSize)
    }

    func testTheDrawerSectionsAreTrimmedComparedWithTheScreens() {
        XCTAssertEqual(MaxTheme.Spacing.drawerSectionGap, 24)
        XCTAssertLessThan(MaxTheme.Spacing.drawerSectionGap, MaxTheme.Spacing.sectionGap)
    }
}
