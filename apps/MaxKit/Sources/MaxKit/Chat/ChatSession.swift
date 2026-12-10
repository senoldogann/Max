import Foundation
import Observation

/// A message from maxd that the chat cannot show.
public enum ChatMappingError: Error, Equatable {
    case unknownRole(String)
    case invalidID(String)
    case invalidDate(String)
}

/// A stored message as the chat shows it. Engine ids are 32 hex digits; dates are ISO 8601,
/// with or without fractional seconds (Python's `isoformat` drops them when they are zero).
public func chatMessage(from message: MessageOut) throws -> ChatMessage {
    let role: ChatMessage.Role
    switch message.role {
    case "user": role = .owner
    case "assistant": role = .assistant
    default: throw ChatMappingError.unknownRole(message.role)
    }
    return ChatMessage(
        id: try uuid(fromHex: message.id),
        role: role,
        text: message.text,
        date: try isoDate(message.createdAt),
        failure: message.failure.map(failureCaption(for:))
    )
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
    let fractional = ISO8601DateFormatter()
    fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    let whole = ISO8601DateFormatter()
    whole.formatOptions = [.withInternetDateTime]
    guard let date = fractional.date(from: text) ?? whole.date(from: text) else {
        throw ChatMappingError.invalidDate(text)
    }
    return date
}

/// One conversation with maxd: loads it, sends the owner's messages and streams the replies.
///
/// A thin adapter: every change to the transcript goes through the pure functions in
/// `ChatTranscript.swift`.
@MainActor
@Observable
public final class ChatSession {
    public private(set) var transcript = ChatTranscript.idle(messages: [])
    public private(set) var isConnected = false
    public var draft = ""

    private let client: MaxClient
    private var conversationID: String?

    public init(client: MaxClient) {
        self.client = client
    }

    public var avatarState: AvatarState {
        resolveAvatarState(avatarSnapshot(of: transcript, isConnected: isConnected))
    }

    /// Connects and opens the most recent conversation, or a new one.
    public func start() async {
        do {
            _ = try await client.health()
            let conversation = try await latestConversation()
            let stored = try await client.messages(conversationID: conversation.id)
            conversationID = conversation.id
            transcript = .idle(messages: try stored.map(chatMessage(from:)))
            isConnected = true
        } catch {
            isConnected = false
            transcript = failingRun(with: error.localizedDescription, in: transcript)
        }
    }

    /// Sends the draft and streams the reply into the transcript.
    public func send() async {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !transcript.isRunning, let conversationID else { return }
        draft = ""
        transcript = startingRun(with: text, at: .now, in: transcript)
        do {
            let run = try await client.sendMessage(conversationID: conversationID, text: text)
            for try await event in client.events(runID: run.runID) {
                transcript = applying(event, at: .now, to: transcript)
            }
        } catch {
            transcript = failingRun(with: error.localizedDescription, in: transcript)
        }
    }

    /// Sends the owner's decision for one pending approval. The card shows
    /// the final state on success, and maxd's own message when the approval
    /// is no longer pending.
    public func decideApproval(id: String, allow: Bool) async {
        guard let approval = transcript.approvals.first(where: { $0.id == id }),
            approval.status == .pending, !approval.isDeciding
        else { return }
        transcript = decidingApproval(id: id, in: transcript)
        do {
            let decided = try await client.decideApproval(id: id, allow: allow)
            transcript = decidedApproval(decided, in: transcript)
        } catch {
            transcript = failingApprovalDecision(
                id: id, message: decisionErrorMessage(for: error), in: transcript
            )
        }
    }

    /// The avatar finished playing a reaction.
    public func reactionFinished(_ state: AvatarState) {
        transcript.pendingReactions = transcript.pendingReactions.filter { $0.state != state }
    }

    private func latestConversation() async throws -> ConversationOut {
        let conversations = try await client.conversations()
        if let latest = conversations.max(by: { $0.createdAt < $1.createdAt }) {
            return latest
        }
        return try await client.createConversation(title: nil)
    }
}

/// The message the approval card shows when sending a decision fails: the
/// `detail` maxd answered with, such as its 409 for an approval that is no
/// longer pending, and the error's own words otherwise.
func decisionErrorMessage(for error: Error) -> String {
    if let clientError = error as? MaxClientError,
        case .http(_, let body) = clientError,
        let fields = try? JSONDecoder().decode([String: String].self, from: Data(body.utf8)),
        let detail = fields["detail"]
    {
        return detail
    }
    return error.localizedDescription
}
