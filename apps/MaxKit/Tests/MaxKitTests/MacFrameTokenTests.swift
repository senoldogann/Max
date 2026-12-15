import XCTest
@testable import MaxKit

/// The Mac frame tokens of `docs/mac-design.md` ("Tokens"), pinned so a
/// later step cannot drift from the note by accident.
final class MacFrameTokenTests: XCTestCase {

    func testRailAndColumnMeasures() {
        XCTAssertEqual(MaxTheme.Spacing.railWidth, 84)
        XCTAssertEqual(MaxTheme.Spacing.railIconSize, MaxTheme.Spacing.rowIconSize)
        XCTAssertEqual(MaxTheme.Spacing.railSelectionSize, 44)
        XCTAssertEqual(MaxTheme.Spacing.railAvatarSize, 56)
        XCTAssertEqual(MaxTheme.Spacing.chatColumnWidth, 720)
        XCTAssertEqual(MaxTheme.Spacing.pageColumnWidth, 900)
        XCTAssertEqual(MaxTheme.Spacing.inspectorWidth, 420)
        XCTAssertEqual(MaxTheme.Spacing.composerHeight, 64)
        XCTAssertEqual(MaxTheme.Spacing.chatListPanelWidth, 340)
        // Task 670: Mac content-page rows are at least the 28 pt Mac
        // control size, macOS standard density.
        XCTAssertEqual(MaxTheme.Spacing.macRowMinHeight, 28)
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

    /// Step 2 (chat dress): `macChatBody` is 16 pt at 1.45 line height,
    /// carried as spacing over SF Pro's own ~19.8 pt leading at that size;
    /// the shared body style keeps the chat's 1 pt.
    func testMacChatBodyLineHeight() {
        XCTAssertEqual(MaxTheme.TextStyle.macChatBody.lineSpacing, 3.4, accuracy: 0.001)
        XCTAssertEqual(19.8 + MaxTheme.TextStyle.macChatBody.lineSpacing, 16 * 1.45, accuracy: 0.001)
        XCTAssertEqual(MaxTheme.TextStyle.body.lineSpacing, 1)
    }
}
