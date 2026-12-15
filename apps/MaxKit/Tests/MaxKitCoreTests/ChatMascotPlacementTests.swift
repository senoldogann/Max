import XCTest

@testable import MaxKitCore

/// The Mac's large mascot (task 537): the inspector header while that
/// panel is open, the middle of an empty chat while it is closed, and
/// nowhere else. The rail's smaller mascot stays in both states.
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

    /// Once there is something to read, the centre mascot is gone: it
    /// never sits over or above the transcript.
    func testAChatWithMessagesAndNoInspectorShowsNoLargeMascot() {
        XCTAssertNil(
            chatMascotPlacement(isChatShown: true, inspectorIsOpen: false, showsEmptyChat: false)
        )
    }

    func testNoChatOnScreenMeansNoLargeMascot() {
        XCTAssertNil(
            chatMascotPlacement(isChatShown: false, inspectorIsOpen: false, showsEmptyChat: true)
        )
        XCTAssertNil(
            chatMascotPlacement(isChatShown: false, inspectorIsOpen: true, showsEmptyChat: false)
        )
    }

    /// Every place answers to its own identifier, so the Mac UI test can
    /// say where the large mascot is.
    func testEveryPlaceHasItsOwnAccessibilityIdentifier() {
        let identifiers = ChatMascotPlacement.allCases.map(\.accessibilityIdentifier)
        XCTAssertEqual(Set(identifiers).count, identifiers.count)
        XCTAssertEqual(ChatMascotPlacement.inspector.accessibilityIdentifier, "mascot-inspector")
        XCTAssertEqual(ChatMascotPlacement.emptyChat.accessibilityIdentifier, "mascot-chat-empty")
    }

    /// The empty chat's mascot bobs gently, and Reduce Motion holds it
    /// still.
    func testReduceMotionKeepsTheEmptyChatMascotStill() {
        XCTAssertTrue(emptyChatMascotBobs(reduceMotion: false))
        XCTAssertFalse(emptyChatMascotBobs(reduceMotion: true))
    }
}
