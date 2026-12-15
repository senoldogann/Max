import Foundation
import XCTest
@testable import MaxKit

final class ChatCacheTests: XCTestCase {

    private let savedAt = Date(timeIntervalSince1970: 1_796_870_400)
    private var temporaryDirectories: [URL] = []

    override func tearDown() {
        for directory in temporaryDirectories {
            try? FileManager.default.removeItem(at: directory)
        }
        temporaryDirectories = []
        super.tearDown()
    }

    private func sampleCache() -> ChatCache {
        ChatCache(
            version: ChatCache.currentVersion,
            scope: "pairing-a",
            conversationID: "c1",
            messages: [
                MessageOut(
                    id: "4e1e9d99f1fe4f4bb4885f195cbccf36",
                    conversationID: "c1",
                    role: "user",
                    text: "Merhaba",
                    createdAt: "2026-12-10T02:34:33.572808+00:00",
                    failure: MessageFailureOut(code: .quota, message: "limit used up", errorDetail: nil)
                ),
                MessageOut(
                    id: "5e1e9d99f1fe4f4bb4885f195cbccf36",
                    conversationID: "c1",
                    role: "assistant",
                    text: "Merhaba!",
                    createdAt: "2026-12-10T02:34:35+00:00",
                    failure: nil
                ),
            ],
            savedAt: savedAt
        )
    }

    private func sampleMessages() throws -> [ChatMessage] {
        try sampleCache().messages.map(chatMessage(from:))
    }

    private func temporaryDirectory() throws -> URL {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        temporaryDirectories.append(directory)
        return directory
    }

    func testCodecRoundTrip() throws {
        let cache = sampleCache()
        XCTAssertEqual(try decodeChatCache(encodeChatCache(cache)), cache)
    }

    /// Found while merging Skills #419 with scheduled event lines from #466:
    /// the cache discarded the kind, making an offline event look owner-authored.
    func testScheduledEventKindSurvivesSavingAndReopeningOffline() throws {
        let restored = try roundTripMessage(kind: .scheduledEvent)
        XCTAssertEqual(restored.stored.kind, .scheduledEvent)
        XCTAssertTrue(restored.mapped.isScheduledEvent)
    }

    /// The #419 merge review also checked old entries and kinds from newer engines.
    func testUnknownAndMissingKindsKeepTheirMeaningInTheCache() throws {
        let kinds: [MessageKind?] = [.unknown("future_event"), nil]
        for kind in kinds {
            let restored = try roundTripMessage(kind: kind)
            XCTAssertEqual(restored.stored.kind, kind)
            XCTAssertFalse(restored.mapped.isScheduledEvent)
        }
    }

    private func roundTripMessage(kind: MessageKind?) throws -> (
        stored: MessageOut, mapped: ChatMessage
    ) {
        var cache = sampleCache()
        var received = cache.messages[0]
        received.kind = kind
        let liveMessage = try chatMessage(from: received)
        cache.messages = [messageOut(from: liveMessage, conversationID: cache.conversationID)]

        let restored = try decodeChatCache(encodeChatCache(cache))
        let stored = try XCTUnwrap(restored.messages.first)
        let opening = resolveChatStart(
            connection: .unreachable(error: "Connection refused", reason: .noAnswer),
            cache: .cache(restored)
        )
        guard case .readOnly(let messages, _, _, _) = opening else {
            XCTFail("Expected cached history to open read-only.")
            return (stored, try chatMessage(from: stored))
        }
        return (stored, try XCTUnwrap(messages.first))
    }

    func testVersionMismatchThrowsBeforeDecoding() throws {
        // The messages are not messages at all: a stale cache must fail on the
        // version alone, never decode partially.
        let stale = """
            {"version":99,"conversation_id":"c1","messages":"not messages","saved_at":"2026-12-10T02:34:33Z"}
            """.data(using: .utf8)!
        XCTAssertThrowsError(try decodeChatCache(stale)) { error in
            XCTAssertEqual(error as? ChatCacheError, .versionMismatch(found: 99))
        }

        var encoded = sampleCache()
        encoded.version = 2
        XCTAssertThrowsError(try decodeChatCache(encodeChatCache(encoded))) { error in
            XCTAssertEqual(error as? ChatCacheError, .versionMismatch(found: 2))
        }
    }

    func testCacheWithoutAVersionDoesNotDecode() {
        let missing = """
            {"conversation_id":"c1","messages":[],"saved_at":"2026-12-10T02:34:33Z"}
            """.data(using: .utf8)!
        XCTAssertThrowsError(try decodeChatCache(missing))
    }

    func testCachedMessageMapsBackToTheTranscriptMessage() throws {
        let original = ChatMessage(
            id: UUID(uuidString: "4E1E9D99-F1FE-4F4B-B488-5F195CBCCF36")!,
            role: .owner,
            text: "Merhaba",
            date: Date(timeIntervalSince1970: 1_796_870_073.572),
            failure: "Max stopped before this reply finished."
        )
        let stored = messageOut(from: original, conversationID: "c1")
        XCTAssertEqual(stored.id, "4e1e9d99f1fe4f4bb4885f195cbccf36")
        XCTAssertEqual(stored.role, "user")
        XCTAssertEqual(stored.failure?.code, .cachedCaption)
        XCTAssertEqual(try chatMessage(from: stored, locale: Locale(identifier: "tr")), original)
    }

    func testLiveConnectionWinsOverCache() throws {
        let messages = try sampleMessages()
        XCTAssertEqual(
            resolveChatStart(connection: .connected(messages), cache: .cache(sampleCache())),
            .live(messages: messages)
        )
    }

    func testUnreachableWithCacheShowsHistoryReadOnly() throws {
        let messages = try sampleMessages()
        XCTAssertEqual(
            resolveChatStart(
                connection: .unreachable(error: "Connection refused", reason: .noAnswer),
                cache: .cache(sampleCache())
            ),
            .readOnly(
                messages: messages, savedAt: savedAt, error: "Connection refused", reason: .noAnswer
            )
        )
    }

    func testUnreachableWithoutCacheKeepsTheError() {
        XCTAssertEqual(
            resolveChatStart(
                connection: .unreachable(error: "Connection refused", reason: .noAnswer),
                cache: .none
            ),
            .failed(error: "Connection refused")
        )
    }

    func testUnreadableCacheShowsTheCacheError() {
        XCTAssertEqual(
            resolveChatStart(
                connection: .unreachable(error: "Connection refused", reason: .noAnswer),
                cache: .failed("Chat cache version 2 is not supported.")
            ),
            .failed(error: "Chat cache version 2 is not supported.")
        )
    }

    func testCacheWithAnUnmappableMessageShowsThatError() {
        var cache = sampleCache()
        cache.messages[0].id = "not-a-message-id"
        XCTAssertEqual(
            resolveChatStart(
                connection: .unreachable(error: "Connection refused", reason: .noAnswer),
                cache: .cache(cache)
            ),
            .failed(error: String(localized: "Invalid message id: \("not-a-message-id").", table: "Chat", bundle: .module))
        )
    }

    /// The unknown-role error's English copy, resolved from the catalog in
    /// en_US: the error above compares against the catalog in the
    /// machine's locale, so this test pins the key's English value.
    func testUnknownRoleErrorIsEnglishInEnglishLocale() {
        XCTAssertEqual(
            englishString("Unknown message role: \("system").", table: "Localizable"), "Unknown message role: system."
        )
    }

    func testStoreMissingFileIsNoCache() throws {
        XCTAssertNil(try ChatCacheStore(directory: temporaryDirectory()).load())
    }

    func testStoreRoundTrip() throws {
        let store = ChatCacheStore(directory: try temporaryDirectory())
        try store.save(sampleCache())
        XCTAssertEqual(try store.load(), sampleCache())
    }

    func testStoreCorruptFileThrows() throws {
        let directory = try temporaryDirectory()
        try Data("not json".utf8).write(to: directory.appendingPathComponent(ChatCacheStore.fileName))
        XCTAssertThrowsError(try ChatCacheStore(directory: directory).load())
    }

    func testCacheShowsOnlyForThePairingThatWroteIt() {
        let cache = sampleCache()
        XCTAssertEqual(scopedChatCacheLoad(.cache(cache), scope: "pairing-a"), .cache(cache))
        XCTAssertEqual(scopedChatCacheLoad(.cache(cache), scope: "pairing-b"), .none)
        XCTAssertEqual(scopedChatCacheLoad(.none, scope: "pairing-a"), .none)
        XCTAssertEqual(scopedChatCacheLoad(.failed("unreadable"), scope: "pairing-a"), .failed("unreadable"))
    }

    func testCacheWrittenBeforeScopingMatchesNoPairing() throws {
        let legacy = """
            {"version":1,"conversation_id":"c1","messages":[],"saved_at":"2026-12-10T02:34:33Z"}
            """.data(using: .utf8)!
        let decoded = try decodeChatCache(legacy)
        XCTAssertNil(decoded.scope)
        XCTAssertEqual(scopedChatCacheLoad(.cache(decoded), scope: "pairing-a"), .none)
    }

    func testStoreLoadSkipsAnotherPairingsCache() throws {
        let store = ChatCacheStore(directory: try temporaryDirectory())
        try store.save(sampleCache())
        let other = loadedChatCache(from: store, scope: "pairing-b")
        XCTAssertEqual(other.load, .none)
        XCTAssertNil(other.messages)
        let own = loadedChatCache(from: store, scope: "pairing-a")
        XCTAssertEqual(own.load, .cache(sampleCache()))
        XCTAssertEqual(own.messages, try sampleMessages())
    }

    func testRemoveAllDeletesTheCacheAndEveryPendingJournal() throws {
        let store = ChatCacheStore(directory: try temporaryDirectory())
        try store.removeAll()
        try store.save(sampleCache())
        let journal = store.pendingDirectory.appendingPathComponent("some-scope", isDirectory: true)
        try FileManager.default.createDirectory(at: journal, withIntermediateDirectories: true)
        try Data("{}".utf8).write(to: journal.appendingPathComponent("post.json"))

        try store.removeAll()

        XCTAssertNil(try store.load())
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.pendingDirectory.path))
    }

    func testCacheWriteCarriesThePairingScope() {
        let cache = chatCache(of: [], scope: "pairing-a", conversationID: "c1", savedAt: savedAt)
        XCTAssertEqual(cache.scope, "pairing-a")
        XCTAssertEqual(scopedChatCacheLoad(.cache(cache), scope: "pairing-a"), .cache(cache))
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
