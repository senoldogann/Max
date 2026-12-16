import XCTest

@testable import MaxKitCore

/// The Mac's mascot (tasks 537, 795, 854 and 897): in the chat while
/// the inspector is closed — the middle of an empty one, the top
/// centre of one with messages — and in the inspector header while
/// it is open. The rail's smaller mascot shows only where the chat
/// does not.
final class ChatMascotPlacementTests: XCTestCase {

    func testTheEmptyChatHoldsTheMascotOverItsPrompt() {
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, showsEmptyChat: true, isInspectorShown: false),
            .emptyChat
        )
    }

    /// Once there is something to read, the mascot moves from the middle
    /// to the top centre of the column, where the iPhone header keeps it.
    func testAChatWithMessagesShowsTheMascotAtItsTop() {
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, showsEmptyChat: false, isInspectorShown: false),
            .chatHeader
        )
    }

    /// The rail mascot stands down in chat, empty or not, and shows on
    /// every other page so the mascot is never missing or doubled.
    func testTheRailMascotShowsOnlyWhereNoLargeOneDoes() {
        for showsEmptyChat in [false, true] {
            XCTAssertNotNil(
                chatMascotPlacement(
                    isChatShown: true, showsEmptyChat: showsEmptyChat,
                    isInspectorShown: false
                )
            )
        }
        XCTAssertFalse(railShowsMascot(isChatShown: true))
        XCTAssertTrue(railShowsMascot(isChatShown: false))
    }

    func testNoChatOnScreenMeansNoLargeMascot() {
        for showsEmptyChat in [false, true] {
            for isInspectorShown in [false, true] {
                XCTAssertNil(
                    chatMascotPlacement(
                        isChatShown: false, showsEmptyChat: showsEmptyChat,
                        isInspectorShown: isInspectorShown
                    )
                )
            }
        }
    }

    /// While the inspector is open the mascot sits in its header,
    /// empty chat or not, so it never covers the transcript
    /// (owner, 2026-12-16 21:38, task 897); closing the panel
    /// returns it to exactly its chat place.
    func testTheOpenInspectorHoldsTheMascotInItsHeader() {
        for showsEmptyChat in [false, true] {
            XCTAssertEqual(
                chatMascotPlacement(
                    isChatShown: true, showsEmptyChat: showsEmptyChat,
                    isInspectorShown: true
                ),
                .inspectorHeader
            )
        }
        XCTAssertEqual(
            chatMascotPlacement(
                isChatShown: true, showsEmptyChat: true, isInspectorShown: false
            ),
            .emptyChat
        )
        XCTAssertEqual(
            chatMascotPlacement(
                isChatShown: true, showsEmptyChat: false, isInspectorShown: false
            ),
            .chatHeader
        )
    }

    /// Every place answers to its own identifier, so the Mac UI test can
    /// say where the large mascot is.
    func testEveryPlaceHasItsOwnAccessibilityIdentifier() {
        let identifiers = ChatMascotPlacement.allCases.map(\.accessibilityIdentifier)
        XCTAssertEqual(Set(identifiers).count, identifiers.count)
        XCTAssertEqual(ChatMascotPlacement.emptyChat.accessibilityIdentifier, "mascot-chat-empty")
        XCTAssertEqual(ChatMascotPlacement.chatHeader.accessibilityIdentifier, "mascot-chat-header")
        XCTAssertEqual(
            ChatMascotPlacement.inspectorHeader.accessibilityIdentifier,
            "mascot-inspector-header"
        )
    }

    /// The empty chat's mascot bobs gently, and Reduce Motion holds it
    /// still.
    func testReduceMotionKeepsTheEmptyChatMascotStill() {
        XCTAssertTrue(emptyChatMascotBobs(reduceMotion: false))
        XCTAssertFalse(emptyChatMascotBobs(reduceMotion: true))
    }
}
