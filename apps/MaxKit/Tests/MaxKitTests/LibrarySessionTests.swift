import Foundation
import XCTest
@testable import MaxKit

/// The Library screen's session: the newest page behind the `library`
/// version feature, the growing window when the list reaches its end,
/// and the owner's words for a failed fetch (task 572).
@MainActor
final class LibrarySessionTests: XCTestCase {

    /// A load asks the engine for the newest page once its version answer
    /// lists the feature, and the rows land in the session's items.
    func testALoadListsTheNewestPageBehindTheFeature() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = LibrarySession(client: client, limit: 2)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/version", body: Self.versionJSON(features: ["library"]))
        try await answer(requests, "GET /v1/library", body: Self.twoItemsJSON)
        await load.value

        XCTAssertEqual(session.items.map(\.id), ["att-1", "att-2"])
        XCTAssertTrue(session.hasLoaded)
        XCTAssertFalse(session.isLoading)
        XCTAssertNil(session.failure)
    }

    /// An engine that does not list the `library` feature gets no listing
    /// request and no failure: its screen is never reached, so the empty
    /// state is not a problem to read.
    func testAnEngineWithoutTheLibraryFeatureSendsNoListingRequest() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = LibrarySession(client: client, limit: 2)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/version", body: Self.versionJSON(features: ["message_edit"]))
        await load.value

        XCTAssertTrue(session.items.isEmpty)
        XCTAssertFalse(session.hasLoaded)
        XCTAssertNil(session.failure)
        XCTAssertFalse(session.isLoading)
        XCTAssertFalse(requests.hasArrived("GET /v1/library"), "the app probed the library route")
    }

    /// A failed fetch keeps the rows already shown and lands in the
    /// owner's words for the failure, never the engine's detail.
    func testAFailedLoadKeepsTheRowsAndSetsTheOwnerFacingFailure() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = LibrarySession(client: client, limit: 2)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/version", body: Self.versionJSON(features: ["library"]))
        try await answer(requests, "GET /v1/library", body: Self.twoItemsJSON)
        await load.value
        XCTAssertNil(session.failure)

        let reload = Task { await session.load() }
        try await answer(
            requests, "GET /v1/library", status: 500, body: #"{"detail":"store unavailable"}"#
        )
        await reload.value

        XCTAssertEqual(session.items.count, 2, "a failed load dropped the rows")
        XCTAssertEqual(session.failure, ownerFacingText(for: .engineFailed))
        XCTAssertFalse(session.isLoading)
    }

    /// A load-more asks again with the window grown: the three rows the
    /// engine now answers replace the two the first page carried.
    func testLoadMoreGrowsTheWindow() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = LibrarySession(client: client, limit: 2)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/version", body: Self.versionJSON(features: ["library"]))
        try await answer(requests, "GET /v1/library", body: Self.twoItemsJSON)
        await load.value

        let more = Task { await session.loadMore() }
        try await answer(requests, "GET /v1/library", body: Self.threeItemsJSON)
        await more.value

        XCTAssertEqual(session.items.map(\.id), ["att-1", "att-2", "att-3"])
        XCTAssertFalse(session.isLoadingMore)
        XCTAssertNil(session.failure)
    }

    /// A full first page may hide older items, so the screen can
    /// offer Load More; a page that comes back short of the grown
    /// limit is the end, and asking again sends nothing (dot's
    /// audit of #1007: the filtered-empty state stopped there).
    func testCanLoadMoreEndsOnAShortPage() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = LibrarySession(client: client, limit: 2)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/version", body: Self.versionJSON(features: ["library"]))
        try await answer(requests, "GET /v1/library", body: Self.twoItemsJSON)
        await load.value
        XCTAssertTrue(session.canLoadMore)

        let more = Task { await session.loadMore() }
        try await answer(requests, "GET /v1/library", body: Self.threeItemsJSON)
        await more.value
        XCTAssertFalse(session.canLoadMore)

        await session.loadMore()
        XCTAssertFalse(requests.hasArrived("GET /v1/library"), "load-more asked past the end")
    }

    /// Answers the next request with this key, failing the test when the
    /// client never sent it.
    private func answer(
        _ requests: HeldRequests, _ key: String, status: Int = 200, body: String
    ) async throws {
        guard let request = await requests.next(key) else {
            XCTFail("no \(key) arrived")
            throw SessionTestFailure.missingRequest
        }
        request.answer(status: status, body: body)
    }

    private enum SessionTestFailure: Error {
        case missingRequest
    }

    private static func versionJSON(features: [String]) -> String {
        let listed = features.map { "\"\($0)\"" }.joined(separator: ",")
        return """
            {"api_version":3,"engine_version":"0.1.0","chat_queue":true,"features":[\(listed)]}
            """
    }

    private static func itemJSON(id: String, name: String, time: String) -> String {
        """
        {"id":"\(id)","kind":"file","source":"you","name":"\(name)",\
        "content_type":"text/plain","size":7,"created_at":"\(time)",\
        "conversation_id":"chat-1"}
        """
    }

    private static let twoItemsJSON = """
        [\(itemJSON(id: "att-1", name: "one.txt", time: "2026-12-11T08:00:00+00:00")),\
        \(itemJSON(id: "att-2", name: "two.txt", time: "2026-12-10T08:00:00+00:00"))]
        """

    private static let threeItemsJSON = """
        [\(itemJSON(id: "att-1", name: "one.txt", time: "2026-12-11T08:00:00+00:00")),\
        \(itemJSON(id: "att-2", name: "two.txt", time: "2026-12-10T08:00:00+00:00")),\
        \(itemJSON(id: "att-3", name: "three.txt", time: "2026-12-09T08:00:00+00:00"))]
        """
}
