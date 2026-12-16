import XCTest
@testable import MaxKit

/// The Mac frame tokens of `docs/mac-design.md` ("Tokens"), pinned so a
/// later step cannot drift from the note by accident.
final class MacFrameTokenTests: XCTestCase {

    /// Task 794: the owner's rail showed white plates and lost its selection without them.
    @MainActor
    func testPlainRailUsesTheChatAccentOnlyOnTheSelectedGlyph() {
        for swatch in MaxTheme.ChatSwatch.allCases {
            let accent = swatch.accent
            XCTAssertEqual(MaxIconButtonStyle.selected.ink(accent: accent, highlighted: false), accent)
            XCTAssertEqual(MaxIconButtonStyle.selected.ink(accent: accent, highlighted: true), accent)
            XCTAssertNotEqual(MaxIconButtonStyle.quiet.ink(accent: accent, highlighted: false), accent)
            XCTAssertEqual(MaxIconButtonStyle.quiet.ink(accent: accent, highlighted: true), MaxTheme.ColorToken.textPrimary.pair)
            XCTAssertEqual(MaxIconButtonStyle.picture.ink(accent: accent, highlighted: true), MaxTheme.ColorToken.cardText.pair)
        }
    }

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
        XCTAssertEqual(MaxTheme.Spacing.chatListPanelMinHeight, 200)
        XCTAssertEqual(MaxTheme.Spacing.chatListPanelMaxHeight, 440)
        XCTAssertEqual(MaxTheme.Spacing.railAvatarMinSize, 44)
        XCTAssertEqual(MaxTheme.Spacing.macStatusPillMaxWidth, 320)
        XCTAssertEqual(MaxTheme.Spacing.phoneStatusPillMaxWidth, 240)
        XCTAssertEqual(MaxTheme.Spacing.macTranscriptTopInset, 60)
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
        XCTAssertEqual(MaxTheme.Radius.composerMax, MaxTheme.Radius.card)
        XCTAssertEqual(MaxTheme.Radius.questionRow, 12)
        XCTAssertEqual(MaxTheme.Shadow.pillOpacity, 0.08)
        XCTAssertEqual(MaxTheme.Shadow.pillRadius, 12)
        XCTAssertEqual(MaxTheme.Shadow.pillY, 4)
        XCTAssertEqual(MaxTheme.Shadow.modalOpacity, 0.18)
        XCTAssertEqual(MaxTheme.Shadow.modalRadius, 32)
        XCTAssertEqual(MaxTheme.Shadow.modalY, 12)
        XCTAssertEqual(MaxTheme.Shadow.modalScrimOpacity, 0.32)
    }

    /// Task 670 (design pass 536 #12): the Mac styles keep their base
    /// sizes at the default Dynamic Type size and scale relative to the
    /// closest system style; the shared styles are system styles and
    /// carry no fixed base.
    func testMacTypeBaseSizesAndScalingStyles() {
        XCTAssertEqual(MaxTheme.TextStyle.macPageTitle.baseSize, 34)
        XCTAssertEqual(MaxTheme.TextStyle.macPageTitle.scalingStyle, .largeTitle)
        XCTAssertEqual(MaxTheme.TextStyle.macChatBody.baseSize, 16)
        XCTAssertEqual(MaxTheme.TextStyle.macChatBody.scalingStyle, .body)
        XCTAssertNil(MaxTheme.TextStyle.body.baseSize)
        XCTAssertNil(MaxTheme.TextStyle.body.scalingStyle)
        XCTAssertNil(MaxTheme.TextStyle.screenTitle.baseSize)
        XCTAssertNil(MaxTheme.TextStyle.screenTitle.scalingStyle)
    }

    /// Step 2 (chat dress): `macChatBody` is 16 pt at 1.45 line height,
    /// carried as spacing over SF Pro's own ~19.8 pt leading at that size;
    /// the shared body style keeps the chat's 1 pt.
    func testMacChatBodyLineHeight() {
        XCTAssertEqual(MaxTheme.TextStyle.macChatBody.lineSpacing, 3.4, accuracy: 0.001)
        XCTAssertEqual(19.8 + MaxTheme.TextStyle.macChatBody.lineSpacing, 16 * 1.45, accuracy: 0.001)
        XCTAssertEqual(MaxTheme.TextStyle.body.lineSpacing, 1)
    }

    /// Task 669: the chat list panel fits its content between the
    /// height tokens instead of always standing at the maximum.
    func testChatListPanelHeightClampsToTokens() {
        XCTAssertEqual(chatListPanelHeight(contentHeight: 120), 200)
        XCTAssertEqual(chatListPanelHeight(contentHeight: 300), 300)
        XCTAssertEqual(chatListPanelHeight(contentHeight: 900), 440)
    }
}
