import Foundation
import XCTest
@testable import MaxKit

/// How a chat session gates and fetches a reply's pictures (task 623).
/// Each case was found in the independent review of PR #561, which
/// noted that the earlier tests passed without the session's logic.
@MainActor
final class ChatPictureSessionTests: XCTestCase {

    private static let key = "GET /v1/attachments/a1"

    private func makeSession(features: [String]?) throws -> (session: ChatSession, host: String) {
        let (client, host) = PictureEngine.makeClient()
        addTeardownBlock { PictureEngine.release(host: host) }
        let session = ChatSession(
            client: client, speaker: StaleLoadSilentSpeaker(), cacheStore: nil, lastReached: nil
        )
        if let features {
            session.engineInfo = try Self.version(features: features)
        }
        return (session, host)
    }

    private static func version(features: [String]) throws -> VersionOut {
        let list = features.map { "\"\($0)\"" }.joined(separator: ",")
        return try JSONDecoder().decode(
            VersionOut.self,
            from: Data("""
                {"api_version":3,"engine_version":"0.1.0","engine_build":null,
                 "chat_queue":true,"features":[\(list)]}
                """.utf8)
        )
    }

    /// Found in the review of PR #561: the gate the screen used was
    /// never tested. Before the version check, and on an engine that
    /// does not list `attachments`, there is no loader at all.
    func testNoLoaderBeforeTheVersionCheckOrWithoutTheFeature() throws {
        let (before, beforeHost) = try makeSession(features: nil)
        XCTAssertNil(before.engineHasAttachments)
        XCTAssertNil(before.pictureLoader)

        let (without, withoutHost) = try makeSession(features: ["message_edit"])
        XCTAssertEqual(without.engineHasAttachments, false)
        XCTAssertNil(without.pictureLoader)

        let (noList, noListHost) = try makeSession(features: nil)
        noList.engineInfo = try JSONDecoder().decode(
            VersionOut.self,
            from: Data("""
                {"api_version":3,"engine_version":"0.1.0","engine_build":null}
                """.utf8)
        )
        XCTAssertNil(noList.engineHasAttachments)
        XCTAssertNil(noList.pictureLoader)

        for host in [beforeHost, withoutHost, noListHost] {
            XCTAssertEqual(PictureEngine.requests(host: host), [])
        }
    }

    func testTheLoaderFetchesWhenTheEngineListsAttachments() async throws {
        let (session, host) = try makeSession(features: ["attachments"])
        XCTAssertEqual(session.engineHasAttachments, true)
        let loader = try XCTUnwrap(session.pictureLoader)

        let data = try await loader("a1")
        XCTAssertEqual(data, PictureEngine.png)
        XCTAssertEqual(PictureEngine.requests(host: host), [Self.key])
    }

    /// Found in the review of PR #561: `pictureData(id:)` had no test.
    /// A second ask for the same picture is the cache's copy.
    func testASecondAskIsACacheHit() async throws {
        let (session, host) = try makeSession(features: ["attachments"])
        _ = try await session.pictureData(id: "a1")
        let again = try await session.pictureData(id: "a1")
        XCTAssertEqual(again, PictureEngine.png)
        XCTAssertEqual(PictureEngine.requests(host: host), [Self.key])
    }

    /// Found in the review of PR #561: the cache counted entries and
    /// evicted first in, first out. It now keeps a byte budget, and a
    /// hit makes a picture the most recent again.
    func testTheCacheKeepsItsByteBudgetAndAHitRefreshes() async throws {
        let (session, host) = try makeSession(features: ["attachments"])
        session.pictureCache = ChatPictureCache(byteLimit: PictureEngine.png.count * 2)

        _ = try await session.pictureData(id: "a1")
        _ = try await session.pictureData(id: "b2")
        _ = try await session.pictureData(id: "a1")  // a hit: a1 is now the newest
        _ = try await session.pictureData(id: "c3")  // over budget: b2 goes, not a1
        _ = try await session.pictureData(id: "a1")  // still cached
        _ = try await session.pictureData(id: "b2")  // fetched again

        XCTAssertEqual(
            PictureEngine.requests(host: host),
            [
                "GET /v1/attachments/a1", "GET /v1/attachments/b2",
                "GET /v1/attachments/c3", "GET /v1/attachments/b2",
            ]
        )
        XCTAssertLessThanOrEqual(session.pictureCache.totalBytes, PictureEngine.png.count * 2)
    }

    /// Found in the review of PR #561: two misses for the same picture
    /// overlapping across the request each fetched it and left the id
    /// in the cache order twice. They now share one request.
    func testConcurrentAsksShareOneRequest() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        addTeardownBlock { HeldEngine.release(host: host) }
        let session = ChatSession(
            client: client, speaker: StaleLoadSilentSpeaker(), cacheStore: nil, lastReached: nil
        )
        session.engineInfo = try Self.version(features: ["attachments"])

        let first = Task { try await session.pictureData(id: "a1") }
        let request = await requests.next(Self.key)
        XCTAssertNotNil(session.pictureLoads["a1"])
        let second = Task { try await session.pictureData(id: "a1") }
        await Task.yield()
        XCTAssertFalse(requests.hasArrived(Self.key), "a second request went out")
        try XCTUnwrap(request).answer("picture")

        let one = try await first.value
        let two = try await second.value
        XCTAssertEqual(one, Data("picture".utf8))
        XCTAssertEqual(two, one)
        XCTAssertFalse(requests.hasArrived(Self.key))
        XCTAssertEqual(session.pictureCache.order, ["a1"])
        XCTAssertTrue(session.pictureLoads.isEmpty)
    }

    /// Found in the review of PR #561: a hostile id was put in the
    /// bearer-token GET's path unchecked. It never becomes a request.
    func testAHostileIdNeverBecomesARequest() async throws {
        let (session, host) = try makeSession(features: ["attachments"])
        do {
            _ = try await session.pictureData(id: "../conversations/x")
            XCTFail("a hostile id was fetched")
        } catch {}
        do {
            _ = try await session.client.attachmentData(id: "a1/../../v1/settings")
            XCTFail("a hostile id was fetched")
        } catch {}
        XCTAssertEqual(PictureEngine.requests(host: host), [])
    }

    /// Found in the review of PR #561: nothing released the cache on
    /// a memory warning. Clearing it makes the next ask fetch again.
    func testClearingTheCacheFetchesAgain() async throws {
        let (session, host) = try makeSession(features: ["attachments"])
        _ = try await session.pictureData(id: "a1")
        session.clearPictureCache()
        XCTAssertEqual(session.pictureCache.totalBytes, 0)
        _ = try await session.pictureData(id: "a1")
        XCTAssertEqual(PictureEngine.requests(host: host), [Self.key, Self.key])
    }
}
