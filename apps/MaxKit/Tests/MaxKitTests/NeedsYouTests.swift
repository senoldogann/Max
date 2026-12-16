import Foundation
import MaxKit
import XCTest

/// Task 334: the shared Needs you models and the list decoder.
final class NeedsYouTests: XCTestCase {

    private struct Row: Encodable {
        let id: String
        let kind: String
        let runID: String
        let conversationID: String
        let title: String
        let since: String

        enum CodingKeys: String, CodingKey {
            case id
            case kind
            case title
            case since
            case runID = "run_id"
            case conversationID = "conversation_id"
        }
    }

    private struct Body: Encodable {
        let count: Int
        let items: [Row]
    }

    private func makeRow(_ id: String, kind: String) -> Row {
        Row(
            id: id, kind: kind, runID: "run-\(id)", conversationID: "chat-\(id)",
            title: "Title \(id)", since: "2026-01-01T00:00:00+00:00"
        )
    }

    private func decode(_ body: Body) throws -> NeedsYouList {
        let data = try JSONEncoder().encode(body)
        return try JSONDecoder().decode(NeedsYouList.self, from: data)
    }

    func testTheThreeKindsDecodeWithTheirWireFields() throws {
        let list = try decode(
            Body(
                count: 3,
                items: [
                    makeRow("a", kind: "approval"),
                    makeRow("q", kind: "question"),
                    makeRow("b", kind: "blocked"),
                ]
            )
        )
        XCTAssertEqual(list.count, 3)
        XCTAssertEqual(list.items.map(\.kind), [.approval, .question, .blocked])
        let first = list.items[0]
        XCTAssertEqual(first.id, "a")
        XCTAssertEqual(first.runID, "run-a")
        XCTAssertEqual(first.conversationID, "chat-a")
        XCTAssertEqual(first.title, "Title a")
        XCTAssertEqual(first.since, "2026-01-01T00:00:00+00:00")
    }

    func testAnUnknownKindIsDroppedAndTheCountStaysTheEngines() throws {
        let list = try decode(
            Body(
                count: 3,
                items: [
                    makeRow("a", kind: "approval"),
                    makeRow("s", kind: "secret"),
                    makeRow("q", kind: "question"),
                ]
            )
        )
        XCTAssertEqual(list.count, 3)
        XCTAssertEqual(list.items.map(\.id), ["a", "q"])
    }

    func testAnEmptyListDecodes() throws {
        let list = try decode(Body(count: 0, items: []))
        XCTAssertEqual(list, NeedsYouList(count: 0, items: []))
    }

    func testTheListRoundTripsThroughJSON() throws {
        let original = NeedsYouList(
            count: 1,
            items: [
                NeedsYouItem(
                    id: "a", kind: .approval, runID: "run-a", conversationID: "chat-a",
                    title: "Title a", since: "2026-01-01T00:00:00+00:00"
                )
            ]
        )
        let data = try JSONEncoder().encode(original)
        let decoded = try JSONDecoder().decode(NeedsYouList.self, from: data)
        XCTAssertEqual(decoded, original)
    }

    // Task 919 (dot's #1071 review): stale empty is never all clear.
    func testAnEmptyListWithAFailedRefreshIsStaleEmptyNotAllClear() {
        let state = NeedsYouSheetState.resolve(
            isLoading: false, isUnavailable: false,
            list: NeedsYouList(count: 0, items: []), failure: "offline"
        )
        XCTAssertEqual(state, .staleEmpty("offline"))
    }

    func testRowsWithAFailedRefreshStayAsStaleRows() {
        let item = NeedsYouItem(
            id: "a", kind: .approval, runID: "run-a", conversationID: "chat-a",
            title: "Title a", since: "2026-01-01T00:00:00+00:00"
        )
        let state = NeedsYouSheetState.resolve(
            isLoading: false, isUnavailable: false,
            list: NeedsYouList(count: 1, items: [item]), failure: "offline"
        )
        XCTAssertEqual(state, .staleRows("offline"))
    }

    func testAFreshEmptyListIsStillTheEmptyState() {
        let state = NeedsYouSheetState.resolve(
            isLoading: false, isUnavailable: false,
            list: NeedsYouList(count: 0, items: []), failure: nil
        )
        XCTAssertEqual(state, .empty)
    }

    func testAFailureWithNothingCachedIsTheFullFailure() {
        let state = NeedsYouSheetState.resolve(
            isLoading: false, isUnavailable: false, list: nil, failure: "offline"
        )
        XCTAssertEqual(state, .failed("offline"))
    }

    // Failure is kept during a retry: no empty-state flash (task 919).
    func testAStaleEmptyListStaysStaleWhileItsRetryRuns() {
        let state = NeedsYouSheetState.resolve(
            isLoading: true, isUnavailable: false,
            list: NeedsYouList(count: 0, items: []), failure: "offline"
        )
        XCTAssertEqual(state, .staleEmpty("offline"))
    }

    func testLoadingAndUnavailableWinOverAFailure() {
        XCTAssertEqual(
            NeedsYouSheetState.resolve(
                isLoading: true, isUnavailable: false, list: nil, failure: "offline"
            ),
            .loading
        )
        XCTAssertEqual(
            NeedsYouSheetState.resolve(
                isLoading: false, isUnavailable: true,
                list: NeedsYouList(count: 0, items: []), failure: "offline"
            ),
            .unavailable
        )
    }
}
