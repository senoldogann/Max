import Foundation
import XCTest
@testable import MaxKit

/// What the index tells Spotlight to do: which chats are indexed, and which
/// results are removed because their conversation left the list. The sink
/// stands in for CoreSpotlight, so no framework and no device is needed.
final class SpotlightChatIndexTests: XCTestCase {

    private let date = Date(timeIntervalSince1970: 1_800_000_000)

    private func chat(_ id: String, title: String = "Chat") -> SpotlightChat {
        SpotlightChat(conversationID: id, title: title, excerpt: nil, updatedAt: date)!
    }

    /// Results from an earlier run are unknown to this one, so the first
    /// list clears the domain once; later lists never do.
    func testTheFirstListClearsOlderResultsOnceAndLaterListsDoNot() async {
        let sink = RecordingSpotlightSink()
        let index = SpotlightChatIndex(sink: sink)
        await index.replaceAll(with: [chat("a")])
        await index.replaceAll(with: [chat("a")])
        let cleared = await sink.clearedAll
        XCTAssertEqual(cleared, 1)
    }

    func testTheFirstListIndexesEveryChatAndRemovesNothing() async {
        let sink = RecordingSpotlightSink()
        let index = SpotlightChatIndex(sink: sink)
        await index.replaceAll(with: [chat("a"), chat("b")])

        let indexed = await sink.indexed
        let removed = await sink.removed
        XCTAssertEqual(indexed.map { $0.map(\.conversationID) }, [["a", "b"]])
        XCTAssertEqual(removed, [])
        let held = await index.indexedConversationIDs()
        XCTAssertEqual(held, ["a", "b"])
    }

    /// A chat that left the list has its result removed; the chats that are
    /// still there are indexed again, which replaces them under the same
    /// identifier when their title changed.
    func testAChatThatLeftIsRemovedAndTheRestAreIndexedAgain() async {
        let sink = RecordingSpotlightSink()
        let index = SpotlightChatIndex(sink: sink)
        await index.replaceAll(with: [chat("a"), chat("b")])
        await index.replaceAll(with: [chat("a", title: "New title"), chat("c")])

        let removed = await sink.removed
        XCTAssertEqual(removed, [["b"]])
        let indexed = await sink.indexed
        XCTAssertEqual(indexed.map { $0.map(\.conversationID) }, [["a", "b"], ["a", "c"]])
        let held = await index.indexedConversationIDs()
        XCTAssertEqual(held, ["a", "c"])
    }

    func testAnEmptyListRemovesEverythingAndIndexesNothing() async {
        let sink = RecordingSpotlightSink()
        let index = SpotlightChatIndex(sink: sink)
        await index.replaceAll(with: [chat("a")])
        await index.replaceAll(with: [])

        let removed = await sink.removed
        XCTAssertEqual(removed, [["a"]])
        let indexed = await sink.indexed
        XCTAssertEqual(indexed.map { $0.map(\.conversationID) }, [["a"]])
        let held = await index.indexedConversationIDs()
        XCTAssertEqual(held, [])
    }

    /// The same list again changes nothing: no removal, and indexing the
    /// same identifiers is idempotent.
    func testTheSameListTwiceRemovesNothing() async {
        let sink = RecordingSpotlightSink()
        let index = SpotlightChatIndex(sink: sink)
        await index.replaceAll(with: [chat("a")])
        await index.replaceAll(with: [chat("a")])

        let removed = await sink.removed
        XCTAssertEqual(removed, [])
    }

    func testDuplicatesAreIndexedOnceAndTheFirstWins() async {
        let sink = RecordingSpotlightSink()
        let index = SpotlightChatIndex(sink: sink)
        await index.replaceAll(with: [chat("a", title: "First"), chat("a", title: "Second")])

        let indexed = await sink.indexed
        XCTAssertEqual(indexed.count, 1)
        XCTAssertEqual(indexed.first?.count, 1)
        XCTAssertEqual(indexed.first?.first?.title, "First")
    }

    /// Unpairing takes every result away, because they would open chats this
    /// device can no longer reach, including ones an earlier run indexed.
    func testRemoveAllClearsTheDomainAndForgetsTheChats() async {
        let sink = RecordingSpotlightSink()
        let index = SpotlightChatIndex(sink: sink)
        await index.replaceAll(with: [chat("b"), chat("a")])
        await index.removeAll()
        let cleared = await sink.clearedAll
        XCTAssertEqual(cleared, 2, "once for the first list, once for removeAll")
        let held = await index.indexedConversationIDs()
        XCTAssertEqual(held, [])
    }
}

/// Stands in for CoreSpotlight: records what it was told, in order.
private actor RecordingSpotlightSink: SpotlightChatIndexing {
    private(set) var indexed: [[SpotlightChat]] = []
    private(set) var removed: [[String]] = []
    private(set) var clearedAll = 0

    func index(_ chats: [SpotlightChat]) async {
        indexed.append(chats)
    }

    func remove(conversationIDs: [String]) async {
        removed.append(conversationIDs)
    }

    func removeAllChats() async {
        clearedAll += 1
    }
}
