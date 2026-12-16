import Foundation

/// The words and date format an exported chat needs, already localized by
/// the caller, so `chatExportText` stays pure and testable.
public struct ChatExportLabels {
    public let owner: String
    public let assistant: String
    /// The speaker a scheduled run's event turn exports under: the owner
    /// did not write that turn, so it never exports as theirs.
    public let scheduledEvent: String
    public let dateText: (Date) -> String

    public init(
        owner: String, assistant: String, scheduledEvent: String,
        dateText: @escaping (Date) -> String
    ) {
        self.owner = owner
        self.assistant = assistant
        self.scheduledEvent = scheduledEvent
        self.dateText = dateText
    }

    /// The labels in the app's language.
    public static func localized(dateText: @escaping (Date) -> String) -> ChatExportLabels {
        ChatExportLabels(
            owner: String(localized: "You", table: "Chat", bundle: .module),
            assistant: String(localized: "Max", table: "Shared", bundle: .module),
            scheduledEvent: String(localized: "Scheduled work", table: "Shared", bundle: .module),
            dateText: dateText
        )
    }
}

/// The whole chat as one Markdown document: the title as its heading when
/// there is one, then each message under its speaker and date, its text
/// kept as written. Empty messages are left out; a chat with nothing to
/// say exports as an empty string.
public func chatExportText(messages: [ChatMessage], title: String, labels: ChatExportLabels) -> String {
    let sections = messages.compactMap { message in
        exportSection(for: message, labels: labels)
    }
    guard !sections.isEmpty else { return "" }
    let trimmedTitle = title.trimmingCharacters(in: .whitespacesAndNewlines)
    let heading = trimmedTitle.isEmpty ? nil : "# \(trimmedTitle)"
    return ([heading].compactMap { $0 } + sections).joined(separator: "\n\n")
}

/// One message's export section, or nil when the message says nothing.
/// A scheduled run's event turn exports under the event's own name with
/// the text the chat shows for it (the prompt's first line), never as
/// the owner's words and never with the whole instruction.
private func exportSection(for message: ChatMessage, labels: ChatExportLabels) -> String? {
    if message.isScheduledEvent {
        let firstLine = message.text.split(separator: "\n", maxSplits: 1).first.map(String.init)
        let visible = firstLine.flatMap(oneLineText) ?? labels.scheduledEvent
        return "## \(labels.scheduledEvent) — \(labels.dateText(message.date))\n\n\(visible)"
    }
    let text = message.text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !text.isEmpty else { return nil }
    let speaker = message.role.isOwner ? labels.owner : labels.assistant
    return "## \(speaker) — \(labels.dateText(message.date))\n\n\(text)"
}
