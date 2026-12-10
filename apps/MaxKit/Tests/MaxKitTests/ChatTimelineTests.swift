import Foundation
import XCTest
@testable import MaxKit

final class ChatTimelineTests: XCTestCase {
    func testDoneReplacesTheLiveRowWithoutChangingTheReply() {
        let now = Date(timeIntervalSince1970: 100)
        let started = startingRun(with: "Open the page", at: now, in: .idle(messages: []))
        let reading = applying(
            .toolCall(id: "read", name: "browser_look", argumentsJSON: nil), at: now, to: started
        )
        let running = applying(.textDelta("Found it."), at: now, to: reading)
        let finished = applying(.done, at: now, to: running)

        XCTAssertEqual(running.messages, finished.messages)
        let messageIDs = running.messages.map { ChatTimelineRow.ID.message($0.id) }
        XCTAssertEqual(chatTimelineRows(running).map(\.id), [messageIDs[0], .liveActivity, messageIDs[1]])
        let rows = chatTimelineRows(finished)
        XCTAssertEqual(rows.map(\.id), [messageIDs[0], .activitySummary, messageIDs[1]])
        let expectedSummary =
            "\(String(localized: "Used the browser", bundle: .module)) · \(String(localized: "\(1) steps", bundle: .module))"
        XCTAssertEqual(rows[1], .activity(.summary(expectedSummary)))
    }

    /// The activity summary's English copy, resolved from the catalog in
    /// en_US: the summary above compares against the catalog in the
    /// machine's locale, so this test pins the keys' English values.
    func testActivitySummaryIsEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Used the browser"), "Used the browser")
        XCTAssertEqual(englishString("\(1) steps"), "1 step")
    }

    func testApprovalStaysByItsMessageAndNoReplyIsNeededToSummarize() {
        let now = Date(timeIntervalSince1970: 100)
        let started = startingRun(with: "Open the page", at: now, in: .idle(messages: []))
        let reading = applying(
            .toolCall(id: "read", name: "browser_look", argumentsJSON: nil), at: now, to: started
        )
        let waiting = requestingApproval(id: "one", category: .send, summary: "Send", in: reading)
        let stopped = failingRun(with: "Stopped", in: waiting)
        let owner = ChatTimelineRow.ID.message(started.messages[0].id)

        XCTAssertEqual(chatTimelineRows(waiting).map(\.id), [owner, .approval("one"), .liveActivity])
        XCTAssertEqual(chatTimelineRows(stopped).map(\.id), [owner, .approval("one"), .activitySummary])
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
