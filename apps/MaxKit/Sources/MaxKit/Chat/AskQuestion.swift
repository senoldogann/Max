import Foundation

/// One choice of a question the reply asks (docs/rich-replies.md, v1.3).
public struct QuestionOption: Identifiable, Hashable, Sendable {
    /// The engine's option id, "1" to "4"; the Mac number keys use it.
    public let id: String
    public let label: String
    /// One line on what choosing this option leads to; empty when unnamed.
    public let description: String

    public init(id: String, label: String, description: String) {
        self.id = id
        self.label = label
        self.description = description
    }
}

/// One `question` entry: the sentence and its choices, with the owner's answer
/// once the transcript holds one.
public struct AskQuestion: Identifiable, Hashable, Sendable {
    public let id: String
    public let question: String
    public let options: [QuestionOption]
    public let fallback: String
    /// The owner's answer, folded from the first owner message after the
    /// question. Nil while the question still waits.
    public var answer: String?

    public init(
        id: String,
        question: String,
        options: [QuestionOption],
        fallback: String,
        answer: String? = nil
    ) {
        self.id = id
        self.question = question
        self.options = options
        self.fallback = fallback
        self.answer = answer
    }

    public var isAnswered: Bool { answer != nil }
}

/// The engine's limits: one sentence with 2 to 4 options, each with an id and a label.
private let minimumOptions = 2
private let maximumOptions = 4

/// The questions a message carries, or none when the envelope is absent,
/// newer, or holds no question this build can draw.
func askQuestions(from message: MessageOut) -> [AskQuestion] {
    guard message.itemsSchema == richItemsSchema, let items = message.items else { return [] }
    return items.compactMap { item in
        guard item.type == "question",
            let sentence = item.question?.trimmingCharacters(in: .whitespacesAndNewlines),
            !sentence.isEmpty,
            let payload = item.options
        else { return nil }
        let options = payload.compactMap { option -> QuestionOption? in
            guard !option.id.isEmpty, !option.label.isEmpty else { return nil }
            return QuestionOption(id: option.id, label: option.label, description: option.description)
        }
        // A question keeps all of its options or none: a partial list would
        // offer a tap that sends an answer the engine never wrote.
        guard options.count == payload.count,
            (minimumOptions...maximumOptions).contains(options.count)
        else { return nil }
        return AskQuestion(id: item.id, question: sentence, options: options, fallback: item.fallback)
    }
}

/// The transcript with every question's answer folded in.
///
/// v1 has no `reply_to` column: the answer is the text of the first owner
/// message that follows the assistant message holding the question, and no
/// question is answered twice. Both devices and a relaunch derive the same
/// state, because both read the same transcript.
public func foldAnswers(in messages: [ChatMessage]) -> [ChatMessage] {
    var next = messages
    var waiting: Int?
    for index in next.indices {
        if next[index].role == .owner {
            let text = next[index].text.trimmingCharacters(in: .whitespacesAndNewlines)
            // An answer that names its option (task 275) folds onto
            // that question wherever it sits; the transcript order
            // below is the v1.3 fallback for answers without one.
            if let reply = next[index].reply, let optionID = reply.optionID,
               let at = next.firstIndex(where: { $0.id == reply.targetID }),
               let question = next[at].questions.firstIndex(where: {
                   $0.id == reply.itemID && !$0.isAnswered
                       && $0.options.contains(where: { $0.id == optionID })
               }) {
                next[at].questions[question].answer = text
                if waiting == at { waiting = nil }
                continue
            }
            guard let questionAt = waiting, !text.isEmpty else { continue }
            if let option = next[questionAt].questions.firstIndex(where: { !$0.isAnswered }) {
                next[questionAt].questions[option].answer = text
            }
            waiting = nil
        } else if !next[index].questions.isEmpty {
            waiting = index
        }
    }
    return next
}
