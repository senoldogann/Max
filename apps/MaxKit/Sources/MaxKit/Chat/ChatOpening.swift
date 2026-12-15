import Foundation

/// The engine calls opening a chat makes. Live against a `MaxClient`;
/// tests pass fakes to see which calls run and whether they overlap.
public struct ChatOpeningCalls: Sendable {
    public let serverInfo: @Sendable () async throws -> VersionOut
    public let conversations: @Sendable () async throws -> [ConversationOut]
    public let conversation: @Sendable (String) async throws -> ConversationOut
    public let messages: @Sendable (String) async throws -> [MessageOut]

    public init(
        serverInfo: @escaping @Sendable () async throws -> VersionOut,
        conversations: @escaping @Sendable () async throws -> [ConversationOut],
        conversation: @escaping @Sendable (String) async throws -> ConversationOut,
        messages: @escaping @Sendable (String) async throws -> [MessageOut]
    ) {
        self.serverInfo = serverInfo
        self.conversations = conversations
        self.conversation = conversation
        self.messages = messages
    }

    /// The calls against one client.
    public static func live(_ client: MaxClient) -> ChatOpeningCalls {
        ChatOpeningCalls(
            serverInfo: { try await client.serverInfo() },
            conversations: { try await client.conversations(query: nil) },
            conversation: { try await client.conversation(id: $0) },
            messages: { try await client.messages(conversationID: $0) }
        )
    }
}

/// One conversation as an opening fetched it.
public struct OpenedConversation: Equatable, Sendable {
    public let id: String
    public let messages: [MessageOut]
    /// Nil when maxd sent no mode, or the mode could not be read.
    public let approvalMode: ApprovalMode?
    let origin: ConversationOrigin?
}

/// What a cold start's one round found: the engine's version, and the
/// chat to open (nil for a new chat), each with its own failure.
public struct ChatStartRound: Sendable {
    public let server: Result<VersionOut, any Error>
    public let opened: Result<OpenedConversation?, any Error>
}

/// A cold start's fetch, in one parallel round: the version check, the
/// conversation list and, when a cache names a conversation, that
/// conversation's messages, on the bet that it is still the newest chat.
/// A lost bet costs one more round for the newest chat's messages.
public func fetchChatStart(
    cachedConversationID: String?, calls: ChatOpeningCalls
) async -> ChatStartRound {
    async let server = capturedResult { try await calls.serverInfo() }
    async let opened = capturedResult {
        try await fetchMainChat(cachedConversationID: cachedConversationID, calls: calls)
    }
    return ChatStartRound(server: await server, opened: await opened)
}

/// A start that opens a new chat: only the version check, no chat list
/// and no messages, so no other chat is loaded first.
public func fetchNewChatStart(calls: ChatOpeningCalls) async -> ChatStartRound {
    ChatStartRound(server: await capturedResult { try await calls.serverInfo() }, opened: .success(nil))
}

/// A start that opens the chat the replaced session had open, in one
/// parallel round with the version check: the owner stays where they were
/// instead of moving to the newest chat (task 379, item 1). A chat maxd no
/// longer has answers 404 on the opening, and the start leaves it the way
/// the deleted-chat path does.
public func fetchCarriedChatStart(
    id: String, calls: ChatOpeningCalls
) async -> ChatStartRound {
    async let server = capturedResult { try await calls.serverInfo() }
    async let opened: Result<OpenedConversation?, any Error> = capturedResult {
        async let messages = calls.messages(id)
        async let conversation = capturedResult { try await calls.conversation(id) }
        let stored = try await messages
        let mode = try? await conversation.get()
        return OpenedConversation(
            id: id, messages: stored,
            approvalMode: mode.flatMap { conversationApprovalMode($0) },
            origin: mode?.origin
        )
    }
    return ChatStartRound(server: await server, opened: await opened)
}

/// The owner's newest chat with its messages, or nil when there is none.
/// The list and the cached conversation's messages are fetched together.
private func fetchMainChat(
    cachedConversationID: String?, calls: ChatOpeningCalls
) async throws -> OpenedConversation? {
    async let listed = calls.conversations()
    async let speculative: Result<[MessageOut], any Error>? = cachedMessages(
        cachedConversationID: cachedConversationID, calls: calls
    )
    guard let main = mainChatConversation(from: try await listed) else { return nil }
    let messages: [MessageOut]
    if main.id == cachedConversationID, let cached = await speculative {
        messages = try cached.get()
    } else {
        messages = try await calls.messages(main.id)
    }
    return OpenedConversation(
        id: main.id, messages: messages, approvalMode: conversationApprovalMode(main), origin: main.origin
    )
}

/// The cached conversation's messages as a result, or nil without a cache.
/// A failure is kept, not thrown: it only matters when that conversation
/// turns out to be the one to open.
private func cachedMessages(
    cachedConversationID: String?, calls: ChatOpeningCalls
) async -> Result<[MessageOut], any Error>? {
    guard let cachedConversationID else { return nil }
    return await capturedResult { try await calls.messages(cachedConversationID) }
}

/// One conversation's fetch for a chat opened from the drawer, a side
/// chat or the feed: its messages and its approval mode, together.
///
/// A mode that cannot be read leaves it unknown instead of keeping the
/// owner out of the chat they asked for; the failure is returned so the
/// caller logs it.
public func fetchConversationOpening(
    id: String, calls: ChatOpeningCalls
) async throws -> ConversationOpening {
    async let messages = calls.messages(id)
    async let conversation = capturedResult { try await calls.conversation(id) }
    let stored = try await messages
    switch await conversation {
    case .success(let conversation):
        return ConversationOpening(
            opened: OpenedConversation(
                id: id, messages: stored, approvalMode: conversationApprovalMode(conversation),
                origin: conversation.origin
            ),
            modeFailure: nil
        )
    case .failure(let error):
        return ConversationOpening(
            opened: OpenedConversation(id: id, messages: stored, approvalMode: nil, origin: nil),
            modeFailure: error
        )
    }
}

/// One conversation's opening, and why its mode is unknown when it is.
public struct ConversationOpening: Sendable {
    public let opened: OpenedConversation
    public let modeFailure: (any Error)?
}

/// The body's value, or the error it threw.
private func capturedResult<Value: Sendable>(
    _ body: @Sendable () async throws -> Value
) async -> Result<Value, any Error> {
    do {
        return .success(try await body())
    } catch {
        return .failure(error)
    }
}
