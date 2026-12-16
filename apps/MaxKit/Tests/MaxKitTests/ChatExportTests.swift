import Foundation
import XCTest
@testable import MaxKit

/// The chat export: one Markdown section per message, in order, with the
/// speaker and the date over each. Pure, so the tests compare it directly.
final class ChatExportTests: XCTestCase {

    private let labels = ChatExportLabels(
        owner: "You",
        assistant: "Max",
        scheduledEvent: "Scheduled work",
        dateText: { _ in "11 Dec 2026, 13:26" }
    )

    private func message(_ role: ChatMessage.Role, _ text: String) -> ChatMessage {
        ChatMessage(id: UUID(), role: role, text: text, date: Date(timeIntervalSince1970: 0), failure: nil)
    }

    func testExportKeepsOrderSpeakersAndMarkdown() {
        let messages = [
            message(.owner, "Summarize the **invoices**."),
            message(.assistant, "# Done\n\nTwo invoices are ready."),
            message(.owner, "Thanks."),
        ]

        XCTAssertEqual(
            chatExportText(messages: messages, title: "Invoices", labels: labels),
            """
            # Invoices

            ## You — 11 Dec 2026, 13:26

            Summarize the **invoices**.

            ## Max — 11 Dec 2026, 13:26

            # Done

            Two invoices are ready.

            ## You — 11 Dec 2026, 13:26

            Thanks.
            """
        )
    }

    func testExportWithoutTitleStartsAtTheFirstMessage() {
        let messages = [message(.assistant, "Hi.")]

        XCTAssertEqual(
            chatExportText(messages: messages, title: "  ", labels: labels),
            "## Max — 11 Dec 2026, 13:26\n\nHi."
        )
    }

    func testExportSkipsEmptyMessagesAndTrimsTheRest() {
        let messages = [
            message(.owner, "   "),
            message(.assistant, "\n  Hello.  \n"),
            message(.assistant, ""),
        ]

        XCTAssertEqual(
            chatExportText(messages: messages, title: "", labels: labels),
            "## Max — 11 Dec 2026, 13:26\n\nHello."
        )
    }

    func testExportOfNothingIsEmpty() {
        XCTAssertEqual(chatExportText(messages: [], title: "Invoices", labels: labels), "")
        XCTAssertEqual(
            chatExportText(messages: [message(.owner, "  ")], title: "Invoices", labels: labels),
            ""
        )
    }

    /// Task 789: a scheduled run's instruction is not the owner's words;
    /// it exports under the event's name with the visible first line.
    func testExportNamesAScheduledEventAndShowsOnlyItsFirstLine() {
        var event = message(.owner, "Morning summary\nRead the mail and summarize it in detail.")
        event.messageKind = .scheduledEvent
        let messages = [event, message(.assistant, "Two invoices are ready.")]

        XCTAssertEqual(
            chatExportText(messages: messages, title: "", labels: labels),
            """
            ## Scheduled work — 11 Dec 2026, 13:26

            Morning summary

            ## Max — 11 Dec 2026, 13:26

            Two invoices are ready.
            """
        )
    }

    func testExportUsesEachMessagesOwnDate() {
        let labels = ChatExportLabels(
            owner: "You",
            assistant: "Max",
            scheduledEvent: "Scheduled work",
            dateText: { date in "\(Int(date.timeIntervalSince1970))" }
        )
        let first = ChatMessage(
            id: UUID(), role: .owner, text: "One", date: Date(timeIntervalSince1970: 60), failure: nil
        )
        let second = ChatMessage(
            id: UUID(), role: .assistant, text: "Two", date: Date(timeIntervalSince1970: 120), failure: nil
        )

        XCTAssertEqual(
            chatExportText(messages: [first, second], title: "", labels: labels),
            "## You — 60\n\nOne\n\n## Max — 120\n\nTwo"
        )
    }
}
