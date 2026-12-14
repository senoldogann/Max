import XCTest
@testable import MaxKit

/// The Mac frame tokens of `docs/mac-design.md` ("Tokens"), pinned so a
/// later step cannot drift from the note by accident.
final class MacFrameTokenTests: XCTestCase {

    func testRailAndColumnMeasures() {
        XCTAssertEqual(MaxTheme.Spacing.railWidth, 84)
        XCTAssertEqual(MaxTheme.Spacing.railIconSize, MaxTheme.Spacing.rowIconSize)
        XCTAssertEqual(MaxTheme.Spacing.railSelectionSize, 44)
        XCTAssertEqual(MaxTheme.Spacing.railAvatarSize, 48)
        XCTAssertEqual(MaxTheme.Spacing.chatColumnWidth, 720)
        XCTAssertEqual(MaxTheme.Spacing.pageColumnWidth, 900)
        XCTAssertEqual(MaxTheme.Spacing.inspectorWidth, 420)
        XCTAssertEqual(MaxTheme.Spacing.composerHeight, 64)
        XCTAssertEqual(MaxTheme.Spacing.chatListPanelWidth, 340)
        // The reading column the chat already centers in is the chat column.
        XCTAssertEqual(MaxReadableColumn.width, MaxTheme.Spacing.chatColumnWidth)
    }

    func testRadiiAndShadows() {
        XCTAssertEqual(MaxTheme.Radius.bubbleMac, 18)
        XCTAssertEqual(MaxTheme.Radius.bubble, 22)
        XCTAssertEqual(MaxTheme.Radius.panel, MaxTheme.Radius.card)
        XCTAssertEqual(MaxTheme.Radius.modal, 28)
        XCTAssertEqual(MaxTheme.Shadow.pillOpacity, 0.08)
        XCTAssertEqual(MaxTheme.Shadow.pillRadius, 12)
        XCTAssertEqual(MaxTheme.Shadow.pillY, 4)
        XCTAssertEqual(MaxTheme.Shadow.modalOpacity, 0.18)
        XCTAssertEqual(MaxTheme.Shadow.modalRadius, 32)
        XCTAssertEqual(MaxTheme.Shadow.modalY, 12)
        XCTAssertEqual(MaxTheme.Shadow.modalScrimOpacity, 0.32)
    }
}
