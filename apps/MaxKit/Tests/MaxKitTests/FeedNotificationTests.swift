import Foundation
import XCTest
@testable import MaxKit

/// What the Mac app tells the owner about finished scheduled work, and which
/// rows it has already told them about.
final class FeedNotificationTests: XCTestCase {

    private enum Row {
        static let done = item(id: "run-3", status: .done, summary: "Three things need you today.")
        static let older = item(id: "run-1", status: .done, summary: "Older work.")
        static let middle = item(id: "run-2", status: .failed, summary: "Quota reached.")

        static func item(
            id: String, status: FeedStatus, summary: String,
            title: String = "Morning brief", titleKind: FeedTitleKind = .prompt,
            scheduleID: String = "schedule-1", conversationID: String = "chat-1"
        ) -> FeedItem {
            FeedItem(
                id: id,
                scheduleID: scheduleID,
                title: title,
                titleKind: titleKind,
                summary: summary,
                status: status,
                finishedAt: Date(timeIntervalSince1970: 1_800_000_000),
                conversationID: conversationID
            )
        }
    }

    // MARK: - Which rows are new

    /// The feed answers newest first; a notification is posted oldest first,
    /// so the newest banner is the one left on top of the stack.
    func testOnlyUnseenRowsAreReportedOldestFirst() {
        let fresh = newFinishedRuns(
            seenIDs: ["run-1", "run-2"], items: [Row.done, Row.middle, Row.older]
        )
        XCTAssertEqual(fresh.map(\.id), ["run-3"])
    }

    func testEveryRowOfAnEmptySeenSetIsReported() {
        let fresh = newFinishedRuns(seenIDs: [], items: [Row.done, Row.middle, Row.older])
        XCTAssertEqual(fresh.map(\.id), ["run-1", "run-2", "run-3"])
    }

    func testARowRepeatedInsideOneAnswerIsReportedOnce() {
        let fresh = newFinishedRuns(seenIDs: [], items: [Row.done, Row.done])
        XCTAssertEqual(fresh.map(\.id), ["run-3"])
    }

    func testNoFreshRowsReportNothing() {
        let fresh = newFinishedRuns(seenIDs: ["run-1", "run-2", "run-3"], items: [Row.done, Row.middle])
        XCTAssertTrue(fresh.isEmpty)
    }

    // MARK: - The words

    /// Task 899: the same reply was raw Markdown in the row and its banner.
    func testFeedRowAndNoticeSharePlainWordsWithoutEditingTheStoredReply() {
        let locale = Locale(identifier: "tr")
        let item = Row.item(id: "run", status: .done, summary: "**Geldi**\n`bugün`", title: "## Posta")
        let row = feedRowModel(item, now: item.finishedAt, calendar: .current, locale: locale)
        let notice = runFinishedNotification(item, locale: locale)
        XCTAssertEqual(row.title, "Posta")
        XCTAssertEqual(row.subtitle, "Geldi bugün")
        XCTAssertEqual(notice, RunFinishedNotification(title: row.title, body: row.subtitle))
        XCTAssertEqual(item.summary, "**Geldi**\n`bugün`")
        let quiet = Row.item(id: "quiet", status: .done, summary: "**")
        XCTAssertEqual(runFinishedNotification(quiet, locale: locale).body, "Bitti.")
    }

    func testAFinishedRunShowsItsPromptAndItsReply() {
        let text = runFinishedNotification(Row.done, locale: Locale(identifier: "en_US"))
        XCTAssertEqual(text.title, "Morning brief")
        XCTAssertEqual(text.body, "Three things need you today.")
    }

    /// A run that finished without a reply still says so, from the catalog.
    func testAFinishedRunWithoutAReplySaysFinished() {
        let quiet = Row.item(id: "run-4", status: .done, summary: "  \n ")
        XCTAssertEqual(
            runFinishedNotification(quiet, locale: Locale(identifier: "en_US")).body,
            "Finished."
        )
        XCTAssertEqual(
            runFinishedNotification(quiet, locale: Locale(identifier: "tr")).body,
            "Bitti."
        )
    }

    /// A failed run's body is the localized error, never the engine's text.
    func testAFailedRunShowsTheLocalizedError() {
        let failed = Row.item(id: "run-5", status: .failed, summary: "Quota exceeded for this week.")
        XCTAssertEqual(
            runFinishedNotification(failed, locale: Locale(identifier: "en_US")).body,
            "Max could not start this run."
        )
        XCTAssertEqual(
            runFinishedNotification(failed, locale: Locale(identifier: "tr")).body,
            "Max bu işi başlatamadı."
        )
    }

    func testAnInterruptedRunSaysMaxStopped() {
        let interrupted = Row.item(id: "run-6", status: .interrupted, summary: "Stopped.")
        XCTAssertEqual(
            runFinishedNotification(interrupted, locale: Locale(identifier: "en_US")).body,
            "Max stopped before this reply finished."
        )
    }

    /// The engine's own fallback title is formatted by the app, so a Turkish
    /// notification never shows the English text the engine kept.
    func testAFallbackTitleIsLocalized() {
        let fallback = Row.item(
            id: "run-7", status: .done, summary: "Done.", title: "Scheduled work",
            titleKind: .scheduled
        )
        XCTAssertEqual(
            runFinishedNotification(fallback, locale: Locale(identifier: "tr")).title,
            "Zamanlanmış iş"
        )
    }
}
