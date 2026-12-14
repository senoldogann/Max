import Foundation
import XCTest
@testable import MaxKit

/// The handoff payload, its bounds and the route a continued activity gives.
/// Everything here is a decision the receiving device acts on, so it is
/// pinned without a device: a blank id, an unknown type or an unknown screen
/// must never open something.
final class HandoffTests: XCTestCase {

    func testTheActivityTypesAreTheOnesTheInfoPlistsDeclare() {
        XCTAssertEqual(MaxHandoffActivity.chat, "dev.senoldogan.max.chat")
        XCTAssertEqual(MaxHandoffActivity.screen, "dev.senoldogan.max.screen")
        XCTAssertEqual(MaxHandoffActivity.all, ["dev.senoldogan.max.chat", "dev.senoldogan.max.screen"])
        XCTAssertTrue(isHandoffActivity(MaxHandoffActivity.chat))
        XCTAssertTrue(isHandoffActivity(MaxHandoffActivity.screen))
        XCTAssertFalse(isHandoffActivity("dev.senoldogan.max.other"))
        XCTAssertFalse(isHandoffActivity(""))
    }

    func testAChatRoundTripsThroughUserInfo() throws {
        let chat = try XCTUnwrap(
            HandoffChat(conversationID: "conv-1", title: "Trip plan", excerpt: "Book the ferry")
        )
        let info = handoffUserInfo(for: chat)
        XCTAssertEqual(info[HandoffKey.conversationID], "conv-1")
        XCTAssertEqual(info[HandoffKey.title], "Trip plan")
        XCTAssertEqual(info[HandoffKey.excerpt], "Book the ferry")
        XCTAssertEqual(handoffChat(fromUserInfo: info), chat)
    }

    /// A payload with no text still opens the chat: the id is the whole
    /// requirement, and the app names the chat once it loads.
    func testAChatWithoutTextRoundTripsWithOnlyItsID() throws {
        let chat = try XCTUnwrap(HandoffChat(conversationID: "conv-2"))
        let info = handoffUserInfo(for: chat)
        XCTAssertEqual(info, [HandoffKey.conversationID: "conv-2"])
        XCTAssertEqual(handoffChat(fromUserInfo: info), chat)
    }

    func testABlankIDIsNotAConversation() {
        XCTAssertNil(HandoffChat(conversationID: ""))
        XCTAssertNil(HandoffChat(conversationID: "   "))
        XCTAssertNil(HandoffChat(conversationID: "\n\t "))
        XCTAssertNil(handoffChat(fromUserInfo: [HandoffKey.conversationID: " "]))
        XCTAssertNil(handoffChat(fromUserInfo: [HandoffKey.conversationID: 7]))
        XCTAssertNil(handoffChat(fromUserInfo: nil))
        XCTAssertNil(handoffChat(fromUserInfo: [HandoffKey.title: "No id here"]))
    }

    func testTheIDIsTrimmedAndTheTextIsOneLine() throws {
        let chat = try XCTUnwrap(
            HandoffChat(
                conversationID: "  conv-3\n", title: "  Two\nlines  ", excerpt: " A\tb  c "
            )
        )
        XCTAssertEqual(chat.conversationID, "conv-3")
        XCTAssertEqual(chat.title, "Two lines")
        XCTAssertEqual(chat.excerpt, "A b c")
    }

    /// The payload is small on purpose: it never grows with the message the
    /// chat came from.
    func testTheTextIsCapped() throws {
        let title = String(repeating: "t", count: HandoffChat.titleLimit + 40)
        let excerpt = String(repeating: "e", count: HandoffChat.excerptLimit + 40)
        let chat = try XCTUnwrap(HandoffChat(conversationID: "conv-4", title: title, excerpt: excerpt))
        XCTAssertEqual(chat.title?.count, HandoffChat.titleLimit)
        XCTAssertEqual(chat.excerpt?.count, HandoffChat.excerptLimit)

        XCTAssertNil(handoffText("   ", limit: 10))
        XCTAssertEqual(handoffText("  short  ", limit: 10), "short")
        XCTAssertEqual(handoffText("abcdefghij", limit: 4), "abcd")
    }

    func testAScreenRoundTripsThroughUserInfo() {
        let info = screenHandoffUserInfo(for: .feed)
        XCTAssertEqual(info, [HandoffKey.screen: "feed"])
        XCTAssertEqual(handoffScreen(fromUserInfo: info), .feed)
        XCTAssertEqual(handoffScreen(fromUserInfo: [HandoffKey.screen: "goals"]), .goals)
        XCTAssertNil(handoffScreen(fromUserInfo: [HandoffKey.screen: "library"]))
        XCTAssertNil(handoffScreen(fromUserInfo: [HandoffKey.screen: ""]))
        XCTAssertNil(handoffScreen(fromUserInfo: nil))
    }

    func testEveryScreenHasTheMacDestinationsRawValue() {
        let macDestinations: Set<String> = ["chat", "activity", "feed", "ideas", "goals", "schedules"]
        XCTAssertEqual(Set(HandoffScreen.allCases.map(\.rawValue)), macDestinations)
    }

    func testTheRouteIsChosenByActivityType() throws {
        let chat = try XCTUnwrap(HandoffChat(conversationID: "conv-5"))
        XCTAssertEqual(
            handoffRoute(activityType: MaxHandoffActivity.chat, userInfo: handoffUserInfo(for: chat)),
            .chat(chat)
        )
        XCTAssertEqual(
            handoffRoute(activityType: MaxHandoffActivity.screen, userInfo: screenHandoffUserInfo(for: .ideas)),
            .screen(.ideas)
        )
    }

    /// A type Max does not own, or one of Max's with a payload it cannot
    /// use, opens nothing.
    func testAnUnknownTypeOrUnusablePayloadHasNoRoute() {
        XCTAssertNil(handoffRoute(activityType: "com.example.other", userInfo: [HandoffKey.conversationID: "c"]))
        XCTAssertNil(handoffRoute(activityType: MaxHandoffActivity.chat, userInfo: nil))
        XCTAssertNil(handoffRoute(activityType: MaxHandoffActivity.chat, userInfo: [HandoffKey.screen: "feed"]))
        XCTAssertNil(handoffRoute(activityType: MaxHandoffActivity.screen, userInfo: [HandoffKey.conversationID: "c"]))
    }

    func testTheUserActivityCarriesTheRoute() throws {
        let chat = try XCTUnwrap(HandoffChat(conversationID: "conv-6", title: "Dinner"))
        let activity = NSUserActivity(activityType: MaxHandoffActivity.chat)
        activity.userInfo = handoffUserInfo(for: chat)
        XCTAssertEqual(activity.maxHandoffRoute, .chat(chat))

        let foreign = NSUserActivity(activityType: "com.example.other")
        foreign.userInfo = handoffUserInfo(for: chat)
        XCTAssertNil(foreign.maxHandoffRoute)
    }

    /// A conversation opens the chat with its id; a screen opens that screen
    /// and never replaces the chat that was open.
    func testTheOpenDecisionPerRoute() throws {
        let chat = try XCTUnwrap(HandoffChat(conversationID: "conv-7"))
        XCTAssertEqual(
            handoffOpen(for: .chat(chat)),
            HandoffOpen(screen: .chat, conversationID: "conv-7")
        )
        for screen in HandoffScreen.allCases {
            XCTAssertEqual(handoffOpen(for: .screen(screen)), HandoffOpen(screen: screen, conversationID: nil))
        }
    }
}
