import Foundation

/// Mapping maxd's stored messages into the chat's own model.

/// A message from maxd that the chat cannot show.
public enum ChatMappingError: Error, Equatable {
    case invalidID(String)
    case invalidDate(String)
}

extension ChatMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .invalidID(let id): return String(localized: "Invalid message id: \(id).", table: "Chat", bundle: .module)
        case .invalidDate(let text): return String(localized: "Invalid message date: \(text).", table: "Chat", bundle: .module)
        }
    }
}

/// A stored message as the chat shows it. Engine ids are 32 hex digits; dates are ISO 8601,
/// with or without fractional seconds (Python's `isoformat` drops them when they are zero).
public func chatMessage(from message: MessageOut) throws -> ChatMessage {
    try chatMessage(from: message, locale: .current)
}

/// A stored chat as the chat shows it: every message mapped, then every
/// question's answer folded in from the owner message that follows it.
public func chatMessages(from stored: [MessageOut], locale: Locale = .current) throws -> [ChatMessage] {
    foldAnswers(in: try stored.map { try chatMessage(from: $0, locale: locale) })
}

public func chatMessage(from message: MessageOut, locale: Locale) throws -> ChatMessage {
    let role: ChatMessage.Role
    let rawRole: String?
    switch message.role {
    case "user": role = .owner; rawRole = nil
    case "assistant": role = .assistant; rawRole = nil
    default:
        // Whatever the role, the message came from the engine, not the
        // owner, so it shows on the assistant side with its text. The
        // raw role stays on the model for a newer app to render.
        role = .assistant
        rawRole = message.role
    }
    // Cards and questions are drawn only from the envelope this build knows;
    // anything else (or a newer schema) leaves the reply as its text, which
    // says it all.
    let cards = cardLists(from: message)
    let questions = askQuestions(from: message)
    let mail = mailCards(from: message)
    let office = officeFileCards(from: message)
    let drafts = messageDraftCards(from: message)
    // An unknown kind has no words of its own, so the stored text reads
    // instead of an empty line.
    let kindText = (message.textKind?.text(locale: locale)).flatMap { $0.isEmpty ? nil : $0 }
    let storedText = kindText ?? message.text
    let drawn = cards.map(\.id) + questions.map(\.id) + mail.map(\.id) + office.map(\.id)
        + drafts.map(\.id)
    let text = textWithoutItemFallback(storedText, fallbacks: drawnFallbacks(message, drawn: drawn))
    var mapped = ChatMessage(
        id: try uuid(fromHex: message.id),
        role: role,
        text: text,
        date: try isoDate(message.createdAt),
        failure: message.failure.map { runErrorText(for: $0, locale: locale) }
    )
    if let failure = message.failure, failure.code != .cachedCaption {
        mapped.failureSource = failure
    }
    if let kind = message.textKind {
        mapped.engineCopy = EngineMessageCopy(kind: kind, rawText: message.text)
    }
    mapped.messageKind = message.kind
    if role.isOwner, !mapped.isScheduledEvent, let proposal = message.skillProposal,
       (try? uuid(fromHex: proposal.proposalID)) != nil {
        mapped.skillProposalID = proposal.proposalID
    }
    mapped.runID = message.runID
    mapped.runState = message.runState
    mapped.rawRole = rawRole
    mapped.cardLists = cards
    mapped.questions = questions
    mapped.attachments = message.attachments.map(ChatAttachment.init)
    mapped.mailCards = mail
    mapped.officeFileCards = office
    mapped.messageDraftCards = drafts
    if role.isOwner { mapped.replyQuote = message.replyTo.map(chatReplyQuote(from:)) }
    mapped.pictures = chatPictures(from: message)
    mapped.location = message.location
    return mapped
}

/// The fallback lines of the items this build draws, in the envelope's
/// order, which is the order the engine wrote them into the text.
func drawnFallbacks(_ message: MessageOut, drawn: [String]) -> [String] {
    let ids = Set(drawn)
    return (message.items ?? []).filter { ids.contains($0.id) }.map(\.fallback)
}

/// The engine's id for a chat message: its 32 hex digits, no dashes. A queued
/// message's own id is the id maxd stored it under, so the round trip holds.
public func engineMessageID(_ id: UUID) -> String {
    id.uuidString.replacingOccurrences(of: "-", with: "").lowercased()
}

func uuid(fromHex hex: String) throws -> UUID {
    let characters = Array(hex)
    guard characters.count == 32 else { throw ChatMappingError.invalidID(hex) }
    let groups = [0..<8, 8..<12, 12..<16, 16..<20, 20..<32].map { String(characters[$0]) }
    guard let id = UUID(uuidString: groups.joined(separator: "-")) else {
        throw ChatMappingError.invalidID(hex)
    }
    return id
}

func isoDate(_ text: String) throws -> Date {
    guard let date = parseISO8601Date(text) else {
        throw ChatMappingError.invalidDate(text)
    }
    return date
}
