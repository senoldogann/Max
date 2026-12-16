import XCTest

@testable import MaxKitCore

/// The Mac's mascot (tasks 537, 795 and 854): always in the chat —
/// the middle of an empty one, the top centre of one with messages —
/// inspector open or closed. The rail's smaller mascot shows only
/// where the chat does not.
final class ChatMascotPlacementTests: XCTestCase {

    func testTheEmptyChatHoldsTheMascotOverItsPrompt() {
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, showsEmptyChat: true),
            .emptyChat
        )
    }

    /// Once there is something to read, the mascot moves from the middle
    /// to the top centre of the column, where the iPhone header keeps it.
    func testAChatWithMessagesShowsTheMascotAtItsTop() {
        XCTAssertEqual(
            chatMascotPlacement(isChatShown: true, showsEmptyChat: false),
            .chatHeader
        )
    }

    /// The rail mascot stands down in chat, empty or not, and shows on
    /// every other page so the mascot is never missing or doubled.
    func testTheRailMascotShowsOnlyWhereNoLargeOneDoes() {
        for showsEmptyChat in [false, true] {
            XCTAssertNotNil(
                chatMascotPlacement(isChatShown: true, showsEmptyChat: showsEmptyChat)
            )
        }
        XCTAssertFalse(railShowsMascot(isChatShown: true))
        XCTAssertTrue(railShowsMascot(isChatShown: false))
    }

    func testNoChatOnScreenMeansNoLargeMascot() {
        XCTAssertNil(chatMascotPlacement(isChatShown: false, showsEmptyChat: true))
        XCTAssertNil(chatMascotPlacement(isChatShown: false, showsEmptyChat: false))
    }

    /// Every place answers to its own identifier, so the Mac UI test can
    /// say where the large mascot is.
    func testEveryPlaceHasItsOwnAccessibilityIdentifier() {
        let identifiers = ChatMascotPlacement.allCases.map(\.accessibilityIdentifier)
        XCTAssertEqual(Set(identifiers).count, identifiers.count)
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
