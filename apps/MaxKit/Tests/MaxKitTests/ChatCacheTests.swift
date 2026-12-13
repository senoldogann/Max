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
            .failed(error: String(localized: "Invalid message id: \("not-a-message-id").", bundle: .module))
        )
    }

    /// The unknown-role error's English copy, resolved from the catalog in
    /// en_US: the error above compares against the catalog in the
    /// machine's locale, so this test pins the key's English value.
    func testUnknownRoleErrorIsEnglishInEnglishLocale() {
        XCTAssertEqual(
            englishString("Unknown message role: \("system")."), "Unknown message role: system."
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
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
