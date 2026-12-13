import XCTest
@testable import MaxKit

/// The decision whether a chat load's result may still apply. Found in the
/// owner's hardening pass (task 348, findings 2 and 7): loads applied their
/// results after a newer selection.
final class ChatLoadTicketTests: XCTestCase {

    func testASelectionAppliesWhileItIsTheLatest() {
        let ticket = ChatLoadTicket(generation: 3, scope: .selecting)
        XCTAssertTrue(chatLoadApplies(ticket, currentGeneration: 3, openConversationID: "A"))
        XCTAssertTrue(chatLoadApplies(ticket, currentGeneration: 3, openConversationID: nil))
    }

    func testANewerSelectionMakesAnySelectionStale() {
        let ticket = ChatLoadTicket(generation: 3, scope: .selecting)
        XCTAssertFalse(chatLoadApplies(ticket, currentGeneration: 4, openConversationID: "A"))
    }

    func testARefreshAppliesOnlyToTheConversationItStartedFor() {
        let ticket = ChatLoadTicket(generation: 2, scope: .continuing("A"))
        XCTAssertTrue(chatLoadApplies(ticket, currentGeneration: 2, openConversationID: "A"))
        XCTAssertFalse(chatLoadApplies(ticket, currentGeneration: 2, openConversationID: "B"))
        XCTAssertFalse(chatLoadApplies(ticket, currentGeneration: 2, openConversationID: nil))
    }

    func testARefreshIsStaleAfterANewerSelectionOfTheSameConversation() {
        let ticket = ChatLoadTicket(generation: 2, scope: .continuing("A"))
        XCTAssertFalse(chatLoadApplies(ticket, currentGeneration: 3, openConversationID: "A"))
    }

    func testANewChatsCreationAppliesOnlyWhileTheNewChatIsStillOpen() {
        let ticket = ChatLoadTicket(generation: 5, scope: .continuing(nil))
        XCTAssertTrue(chatLoadApplies(ticket, currentGeneration: 5, openConversationID: nil))
        XCTAssertFalse(chatLoadApplies(ticket, currentGeneration: 5, openConversationID: "B"))
        XCTAssertFalse(chatLoadApplies(ticket, currentGeneration: 6, openConversationID: nil))
    }
}
