import Foundation
import XCTest
@testable import MaxKit

/// Rich replies v1.3: the question item and the answer folded from the transcript.
final class QuestionTests: XCTestCase {

    private let labels = [
        "Ev yönetimi paneli olsun",
        "Temizlik ve düzen planı olsun",
        "Üçüncü seçenek",
        "Dördüncü seçenek",
        "Beşinci seçenek",
    ]

    private func message(
        text: String, role: String = "assistant", schema: Int?, items: [MessageItemOut]?
    ) -> MessageOut {
        var message = MessageOut(
            id: String(repeating: "a", count: 32),
            conversationID: "chat",
            role: role,
            text: text,
            createdAt: "2026-12-11T15:00:00+00:00",
            failure: nil
        )
        message.itemsSchema = schema
        message.items = items
        return message
    }

    private func questionItem(
        id: String = "call_q1", options count: Int = 2, fallback: String = ""
    ) -> MessageItemOut {
        let options = (0..<count).map { index in
            QuestionOptionOut(id: "\(index + 1)", label: labels[index], description: "")
        }
        return MessageItemOut(
            id: id,
            type: "question",
            fallback: fallback,
            question: "Ev alanı ne için olsun?",
            options: options
        )
    }

    func testAQuestionMapsWithItsOptions() throws {
        let stored = message(text: "Ev alanı ne için olsun?", schema: 1, items: [questionItem()])
        let mapped = try chatMessage(from: stored)
        XCTAssertEqual(mapped.questions.count, 1)
        XCTAssertEqual(mapped.questions.first?.question, "Ev alanı ne için olsun?")
        XCTAssertEqual(mapped.questions.first?.options.map(\.id), ["1", "2"])
        XCTAssertEqual(mapped.questions.first?.options.first?.label, labels[0])
        XCTAssertFalse(try XCTUnwrap(mapped.questions.first).isAnswered)
    }

    func testAQuestionWithOneOrFiveOptionsIsDropped() throws {
        let one = message(text: "Words.", schema: 1, items: [questionItem(options: 1)])
        let five = message(text: "Words.", schema: 1, items: [questionItem(options: 5)])
        XCTAssertTrue(try chatMessage(from: one).questions.isEmpty)
        XCTAssertTrue(try chatMessage(from: five).questions.isEmpty)
    }

    func testCardsAndAQuestionInOneReplyBothMap() throws {
        let cards = MessageItemOut(
            id: "call_c1",
            type: "cards",
            fallback: "Sony WH-1000XM5 — https://shop.example/1",
            cards: [
                CardOut(
                    title: "Sony WH-1000XM5", subtitle: "Sony", price: "12.999 TL",
                    url: "https://shop.example/1"
                )
            ]
        )
        let stored = message(
            text: "Here is one option.\n\nWhich one?", schema: 1, items: [cards, questionItem()]
        )
        let mapped = try chatMessage(from: stored)
        XCTAssertEqual(mapped.cardLists.count, 1)
        XCTAssertEqual(mapped.questions.count, 1)
        XCTAssertEqual(mapped.text, "Here is one option.\n\nWhich one?")
    }

    func testTheQuestionFallbackLineIsDroppedFromTheBody() throws {
        let fallback = "Ev alanı ne için olsun? 1) Ev yönetimi paneli olsun 2) Temizlik ve düzen planı olsun"
        let stored = message(
            text: "Ev alanı ne için olsun?\n\n\(fallback)",
            schema: 1,
            items: [questionItem(fallback: fallback)]
        )
        XCTAssertEqual(try chatMessage(from: stored).text, "Ev alanı ne için olsun?")
    }

    func testANewerSchemaDrawsTheTextOnly() throws {
        let stored = message(text: "Plain words.", schema: 2, items: [questionItem()])
        let mapped = try chatMessage(from: stored)
        XCTAssertTrue(mapped.questions.isEmpty)
        XCTAssertEqual(mapped.text, "Plain words.")
    }

    func testTheAnswerIsTheFirstOwnerMessageAfterTheQuestion() throws {
        let stored = message(text: "Ev alanı ne için olsun?", schema: 1, items: [questionItem()])
        let question = try chatMessage(from: stored)
        let first = ChatMessage(
            id: UUID(), role: .owner, text: " \(labels[0]) ", date: .now, failure: nil
        )
        let second = ChatMessage(
            id: UUID(), role: .owner, text: labels[1], date: .now, failure: nil
        )

        let folded = foldAnswers(in: [question, first, second])
        XCTAssertEqual(folded[0].questions.first?.answer, labels[0])
        XCTAssertEqual(folded[0].questions.count, 1)
        XCTAssertTrue(try XCTUnwrap(folded[0].questions.first).isAnswered)
    }

    func testAnAnsweredQuestionStaysAnswered() throws {
        let stored = message(text: "Ev alanı ne için olsun?", schema: 1, items: [questionItem()])
        let question = try chatMessage(from: stored)
        let first = ChatMessage(
            id: UUID(), role: .owner, text: labels[0], date: .now, failure: nil
        )
        let again = ChatMessage(
            id: UUID(), role: .owner, text: labels[1], date: .now, failure: nil
        )
        let folded = foldAnswers(in: foldAnswers(in: [question, first]) + [again])
        XCTAssertEqual(folded[0].questions.first?.answer, labels[0])
    }

    /// Found by dot's audit of main d7a237a5 (task 774): a reminder that
    /// fired after a question was folded in as the owner's answer.
    func testAScheduledEventNeverAnswersAQuestion() throws {
        let stored = message(text: "Ev alanı ne için olsun?", schema: 1, items: [questionItem()])
        let question = try chatMessage(from: stored)
        var reminder = ChatMessage(
            id: UUID(), role: .owner, text: "Su iç", date: .now, failure: nil
        )
        reminder.messageKind = .scheduledEvent
        let fired = foldAnswers(in: [question, reminder])
        XCTAssertFalse(try XCTUnwrap(fired[0].questions.first).isAnswered)
        let answer = ChatMessage(
            id: UUID(), role: .owner, text: labels[0], date: .now, failure: nil
        )
        let answered = foldAnswers(in: [question, reminder, answer])
        XCTAssertEqual(answered[0].questions.first?.answer, labels[0])
    }
}
