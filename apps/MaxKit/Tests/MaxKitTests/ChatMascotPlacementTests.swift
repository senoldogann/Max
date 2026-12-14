import XCTest

@testable import MaxKit

/// The Mac's one mascot: the inspector while it is open, else the chat
/// column, and nowhere else. Task 537.
final class ChatMascotPlacementTests: XCTestCase {

    func testTheOpenInspectorHoldsTheMascotEvenWhileTheChatIsEmpty() {
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, inspectorIsOpen: true, showsEmptyChat: true),
            .inspector
        )
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, inspectorIsOpen: true, showsEmptyChat: false),
            .inspector
        )
    }

    func testTheClosedInspectorLeavesTheMascotOverTheEmptyChatPrompt() {
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, inspectorIsOpen: false, showsEmptyChat: true),
            .emptyChat
        )
    }

    func testTheClosedInspectorLeavesTheMascotAtTheTranscriptTopOnceThereIsSomethingToRead() {
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, inspectorIsOpen: false, showsEmptyChat: false),
            .transcriptTop
        )
    }

    func testNoChatOnScreenMeansNoMascot() {
        XCTAssertNil(
            chatMascotPlacement(isChatShown: false, inspectorIsOpen: false, showsEmptyChat: true)
        )
        XCTAssertNil(
            chatMascotPlacement(isChatShown: false, inspectorIsOpen: true, showsEmptyChat: false)
        )
    }

    /// Every place answers to its own identifier, so the Mac UI test can say
    /// where the mascot is and that there is only one.
    func testEveryPlaceHasItsOwnAccessibilityIdentifier() {
        let identifiers = ChatMascotPlacement.allCases.map(\.accessibilityIdentifier)
        XCTAssertEqual(Set(identifiers).count, identifiers.count)
        XCTAssertEqual(ChatMascotPlacement.inspector.accessibilityIdentifier, "mascot-inspector")
        XCTAssertEqual(ChatMascotPlacement.emptyChat.accessibilityIdentifier, "mascot-chat-empty")
        XCTAssertEqual(ChatMascotPlacement.transcriptTop.accessibilityIdentifier, "mascot-chat-transcript")
    }
}
