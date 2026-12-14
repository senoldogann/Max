import CoreSpotlight
import Foundation
import XCTest
@testable import MaxKit

/// What one Spotlight result carries: the words it shows, the words it is
/// found by, its date and the identifiers used to index and to delete it.
/// The CoreSpotlight objects are built from these values, so the values are
/// what a test can and should pin.
final class SpotlightChatTests: XCTestCase {

    private let date = Date(timeIntervalSince1970: 1_800_000_000)

    func testAChatCarriesItsValues() throws {
        let chat = try XCTUnwrap(
            SpotlightChat(
                conversationID: "conv-1", title: "Trip plan", excerpt: "Book the ferry", updatedAt: date
            )
        )
        XCTAssertEqual(chat.conversationID, "conv-1")
        XCTAssertEqual(chat.title, "Trip plan")
        XCTAssertEqual(chat.excerpt, "Book the ferry")
        XCTAssertEqual(chat.updatedAt, date)
        XCTAssertEqual(chat.keywords, [])
        XCTAssertEqual(chat.identifier, "chat.conv-1")
    }

    /// A chat without a title reads the words the drawer shows, never an
    /// empty result.
    func testAnEmptyTitleReadsTheChatFallback() throws {
        for title in [nil, "", "   "] as [String?] {
            let chat = try XCTUnwrap(
                SpotlightChat(conversationID: "conv-2", title: title, excerpt: nil, updatedAt: date)
            )
            XCTAssertEqual(chat.title, SpotlightChat.untitled)
            XCTAssertEqual(chat.title, "New chat")
        }
    }

    func testABlankIDIsNotIndexed() {
        XCTAssertNil(SpotlightChat(conversationID: "", title: "x", excerpt: nil, updatedAt: date))
        XCTAssertNil(SpotlightChat(conversationID: "  \n", title: "x", excerpt: nil, updatedAt: date))
    }

    func testTheExcerptIsOneLineAndCapped() throws {
        let long = String(repeating: "e", count: SpotlightChat.excerptLimit + 30)
        let chat = try XCTUnwrap(
            SpotlightChat(conversationID: "conv-3", title: "t", excerpt: long, updatedAt: date)
        )
        XCTAssertEqual(chat.excerpt?.count, SpotlightChat.excerptLimit)

        let oneLine = try XCTUnwrap(
            SpotlightChat(conversationID: "conv-4", title: "t", excerpt: " Two\nlines\t here ", updatedAt: date)
        )
        XCTAssertEqual(oneLine.excerpt, "Two lines here")

        let blank = try XCTUnwrap(
            SpotlightChat(conversationID: "conv-5", title: "t", excerpt: "  ", updatedAt: date)
        )
        XCTAssertNil(blank.excerpt)
    }

    /// Keywords keep the order they were given, drop blanks, and keep the
    /// first spelling of a word, so the same chat always indexes the same way.
    func testKeywordsAreTrimmedDeduplicatedAndOrdered() throws {
        let chat = try XCTUnwrap(
            SpotlightChat(
                conversationID: "conv-6", title: "t", excerpt: nil, updatedAt: date,
                keywords: ["  Ferry ", "ferry", "", "Trip", " TRIP ", "Oslo"]
            )
        )
        XCTAssertEqual(chat.keywords, ["Ferry", "Trip", "Oslo"])
        XCTAssertEqual(spotlightKeywords(["b", "a", "b"]), ["b", "a"])
        XCTAssertEqual(spotlightKeywords([" ", ""]), [])
    }

    func testTheAttributesShowTheExcerptAndFallBackToTheTitle() throws {
        let withExcerpt = try XCTUnwrap(
            SpotlightChat(conversationID: "conv-7", title: "Trip plan", excerpt: "Book the ferry", updatedAt: date)
        )
        XCTAssertEqual(
            spotlightAttributes(for: withExcerpt),
            SpotlightChatAttributes(
                title: "Trip plan",
                contentDescription: "Book the ferry",
                keywords: [],
                contentModificationDate: date
            )
        )

        let withoutExcerpt = try XCTUnwrap(
            SpotlightChat(conversationID: "conv-8", title: "Trip plan", excerpt: nil, updatedAt: date)
        )
        XCTAssertEqual(spotlightAttributes(for: withoutExcerpt).contentDescription, "Trip plan")

        let untitled = try XCTUnwrap(
            SpotlightChat(conversationID: "conv-9", title: "", excerpt: nil, updatedAt: date)
        )
        let attributes = spotlightAttributes(for: untitled)
        XCTAssertEqual(attributes.title, "New chat")
        XCTAssertEqual(attributes.contentDescription, "New chat")
        XCTAssertEqual(attributes.contentModificationDate, date)
    }

    func testTheIdentifierAndDomainAreStable() {
        XCTAssertEqual(spotlightChatDomainIdentifier, "dev.senoldogan.max.chats")
        XCTAssertEqual(spotlightChatIdentifier(for: "abc"), "chat.abc")
        XCTAssertEqual(spotlightConversationID(fromIdentifier: "chat.abc"), "abc")
        // A conversation id may itself contain the prefix separator.
        XCTAssertEqual(spotlightConversationID(fromIdentifier: "chat.chat.abc"), "chat.abc")
        XCTAssertNil(spotlightConversationID(fromIdentifier: "abc"))
        XCTAssertNil(spotlightConversationID(fromIdentifier: "chat."))
        XCTAssertNil(spotlightConversationID(fromIdentifier: ""))
    }

    func testARowBecomesAChatWithItsLastActivityOrNow() throws {
        let row = DrawerSideChat(id: "conv-10", title: "Invoices", preview: "Send it", activityAt: date)
        let chat = try XCTUnwrap(spotlightChat(from: row, now: date.addingTimeInterval(60)))
        XCTAssertEqual(chat.conversationID, "conv-10")
        XCTAssertEqual(chat.title, "Invoices")
        XCTAssertEqual(chat.excerpt, "Send it")
        XCTAssertEqual(chat.updatedAt, date)

        let undated = DrawerSideChat(id: "conv-11", title: "New chat", preview: nil, activityAt: nil)
        let now = date.addingTimeInterval(60)
        XCTAssertEqual(try XCTUnwrap(spotlightChat(from: undated, now: now)).updatedAt, now)

        let blank = DrawerSideChat(id: " ", title: "x", preview: nil, activityAt: nil)
        XCTAssertNil(spotlightChat(from: blank, now: now))
    }

    /// A tapped result arrives as a Spotlight activity: only one of Max's
    /// own chat identifiers opens a chat.
    func testATappedResultNamesTheChatItWasIndexedUnder() {
        let tapped = NSUserActivity(activityType: CSSearchableItemActionType)
        tapped.userInfo = [CSSearchableItemActivityIdentifier: spotlightChatIdentifier(for: "abc")]
        XCTAssertEqual(tapped.maxSpotlightConversationID, "abc")

        let foreign = NSUserActivity(activityType: CSSearchableItemActionType)
        foreign.userInfo = [CSSearchableItemActivityIdentifier: "other.abc"]
        XCTAssertNil(foreign.maxSpotlightConversationID)

        let wrongType = NSUserActivity(activityType: "dev.senoldogan.max.chat")
        wrongType.userInfo = [CSSearchableItemActivityIdentifier: spotlightChatIdentifier(for: "abc")]
        XCTAssertNil(wrongType.maxSpotlightConversationID)
    }
}
