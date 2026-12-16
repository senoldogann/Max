import XCTest

@testable import MaxKitCore

/// The Mac's mascot (tasks 537 and 795): the inspector header while that
/// panel is open; while it is closed, the chat — the middle of an empty
/// one, the top centre of one with messages. The rail's smaller mascot
/// shows only where neither does.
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

    /// Once there is something to read, the mascot moves from the middle
    /// to the top centre of the column, where the iPhone header keeps it.
    func testAChatWithMessagesAndNoInspectorShowsTheMascotAtItsTop() {
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, inspectorIsOpen: false, showsEmptyChat: false),
            .chatHeader
        )
    }

    /// The rail mascot stands down wherever a large one shows: in chat
    /// with the panel open or closed, empty or not, and over a page with
    /// the panel open. Only a page with the panel closed keeps it.
    func testTheRailMascotShowsOnlyWhereNoLargeOneDoes() {
        for inspectorIsOpen in [false, true] {
            for showsEmptyChat in [false, true] {
                XCTAssertNotNil(
                    chatMascotPlacement(
                        isChatShown: true, inspectorIsOpen: inspectorIsOpen,
                        showsEmptyChat: showsEmptyChat
                    )
                )
                XCTAssertFalse(railShowsMascot(isChatShown: true, inspectorIsOpen: inspectorIsOpen))
            }
        }
        XCTAssertFalse(railShowsMascot(isChatShown: false, inspectorIsOpen: true))
        XCTAssertTrue(railShowsMascot(isChatShown: false, inspectorIsOpen: false))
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
        XCTAssertEqual(ChatMascotPlacement.chatHeader.accessibilityIdentifier, "mascot-chat-header")
    }

    /// The empty chat's mascot bobs gently, and Reduce Motion holds it
    /// still.
    func testReduceMotionKeepsTheEmptyChatMascotStill() {
        XCTAssertTrue(emptyChatMascotBobs(reduceMotion: false))
        XCTAssertFalse(emptyChatMascotBobs(reduceMotion: true))
    }
}
