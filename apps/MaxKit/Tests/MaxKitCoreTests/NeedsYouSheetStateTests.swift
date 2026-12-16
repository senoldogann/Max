import XCTest
@testable import MaxKitCore

/// Task 919's stale-empty rule, in the Linux-runnable core tests so every
/// landq check executes it (task 934): a failed refresh never reads as
/// "nothing waits on you".
final class NeedsYouSheetStateTests: XCTestCase {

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
