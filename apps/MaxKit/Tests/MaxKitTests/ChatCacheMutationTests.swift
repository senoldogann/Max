import Foundation
import XCTest
@testable import MaxKit

final class ChatCacheMutationTests: XCTestCase {
    /// Task 595: an old Mac session's deferred delete could remove the
    /// replacement's newer cache because each session used its own chain.
    @MainActor
    func testAnOldSessionsRemovalPrecedesAReplacementSessionsSave() async throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let oldStore = ChatCacheStore(directory: directory)
        let successorStore = ChatCacheStore(directory: directory)
        let oldCache = ChatCache(
            version: ChatCache.currentVersion, scope: "pairing", conversationID: "A",
            messages: [], savedAt: Date(timeIntervalSince1970: 1_796_870_400)
        )
        var changed = oldCache
        changed.savedAt = oldCache.savedAt.addingTimeInterval(1)
        let replacement = changed
        try oldStore.save(oldCache)

        let entered = AsyncStream<Void>.makeStream()
        let permitRemove = AsyncStream<Void>.makeStream()
        let older = oldStore.enqueueMutation {
            entered.continuation.finish()
            for await _ in permitRemove.stream {}
            do {
                try oldStore.remove()
            } catch {
                XCTFail("The old cache could not be removed: \(error)")
            }
        }
        var started = entered.stream.makeAsyncIterator()
        _ = await started.next()

        let observedRemoval = AsyncStream<Bool>.makeStream()
        let newer = successorStore.enqueueMutation {
            defer { observedRemoval.continuation.finish() }
            do {
                observedRemoval.continuation.yield(try successorStore.load() == nil)
                try successorStore.save(replacement)
            } catch {
                XCTFail("The replacement cache could not be written: \(error)")
            }
        }

        permitRemove.continuation.finish()
        await newer.value
        await older.value
        var observed = observedRemoval.stream.makeAsyncIterator()
        let sawRemoval = await observed.next()
        XCTAssertEqual(sawRemoval, true)
        XCTAssertEqual(try successorStore.load(), replacement)
    }

    /// Review of PR 386 (finding 3): the Mac passed `onErased: {}` to the
    /// privacy screen, so an owner erase left the cached transcripts and
    /// the unsent-message journals on disk. The removal also follows a
    /// cache write queued before it, so that write cannot bring them back.
    @MainActor
    func testMacEraseCallbackDeletesTheCacheAndEveryPendingJournal() async throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = ChatCacheStore(directory: directory)
        let cache = ChatCache(
            version: ChatCache.currentVersion, scope: "pairing", conversationID: "A",
            messages: [], savedAt: Date(timeIntervalSince1970: 1_796_870_400)
        )
        try store.save(cache)
        let journal = store.pendingDirectory.appendingPathComponent("pairing", isDirectory: true)
        try FileManager.default.createDirectory(at: journal, withIntermediateDirectories: true)
        try Data("{}".utf8).write(to: journal.appendingPathComponent("post.json"))
        let queuedWrite = store.enqueueMutation { try? store.save(cache) }

        ChatCacheStore.afterOwnerErase(store)()
        await queuedWrite.value
        // The removal runs on the cache file's mutation chain, so a later
        // mutation on that chain finishes only after it.
        await store.enqueueMutation {}.value

        XCTAssertNil(try store.load())
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.pendingDirectory.path))
    }
}
