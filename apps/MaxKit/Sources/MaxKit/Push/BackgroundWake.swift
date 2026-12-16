import Foundation

/// A silent wake-up push, decoded (task 407): maxd sends one beside
/// the alert on a reply, approval or secret card, or run end.
/// Payload: `kind: "background"`, an `event`, ids only, never
/// content. The badge rides `aps`; iOS applies it regardless.
public struct BackgroundWake: Equatable, Sendable {
    public enum Event: Equatable, Sendable {
        case reply, approval, secretRequest, runEnded, unknown
    }

    public let event: Event
    public let conversationID, approvalID, requestID, runID: String?
}

/// Decodes user info into a wake-up, or nil for any other payload;
/// a non-string or empty id is dropped, as `pushKind` drops ids.
public nonisolated func backgroundWake(userInfo: [String: Any]) -> BackgroundWake? {
    guard userInfo["kind"] as? String == "background" else { return nil }
    // A newer engine's event is `unknown` and still refreshes.
    let events: [String: BackgroundWake.Event] = [
        "reply": .reply, "approval": .approval,
        "secret_request": .secretRequest, "run_ended": .runEnded,
    ]
    let event = events[userInfo["event"] as? String ?? ""] ?? .unknown
    return BackgroundWake(
        event: event, conversationID: wakeID(userInfo["conversation_id"]),
        approvalID: wakeID(userInfo["approval_id"]),
        requestID: wakeID(userInfo["request_id"]), runID: wakeID(userInfo["run_id"]))
}

private nonisolated func wakeID(_ value: Any?) -> String? {
    (value as? String).flatMap { $0.isEmpty ? nil : $0 }
}

/// How one refresh ended: `newData` only when something changed.
public enum BackgroundRefreshResult: Equatable, Sendable {
    case newData, noData, failed
}

/// Approvals have no disk cache; the named one waiting is its change.
public func backgroundRefreshResult(
    reachedEngine: Bool, cacheChanged: Bool, namedApprovalPending: Bool
) -> BackgroundRefreshResult {
    guard reachedEngine else { return .failed }
    return cacheChanged || namedApprovalPending ? .newData : .noData
}

// Whether fetched messages change the cache (unchanged: no rewrite).
public func backgroundCacheChanged(
    existing: ChatCache?, scope: String, conversationID: String, messages: [MessageOut]
) -> Bool {
    guard let existing, existing.scope == scope,
        existing.conversationID == conversationID else { return true }
    return existing.messages != messages
}

/// The engine reads one refresh makes; tests pass fakes. Pending
/// approvals are ids alone: a wake-up holds no summary.
public struct BackgroundRefreshCalls: Sendable {
    public let conversations: @Sendable () async throws -> [ConversationOut]
    public let messages: @Sendable (String) async throws -> [MessageOut]
    public let pendingApprovalIDs: @Sendable () async throws -> [String]

    public static func live(_ client: MaxClient) -> BackgroundRefreshCalls {
        BackgroundRefreshCalls(
            conversations: { try await client.conversations(query: nil) },
            messages: { try await client.messages(conversationID: $0) },
            // The approvals screen's pending page.
            pendingApprovalIDs: {
                try await client.listApprovals(status: .pending, limit: 30).map(\.id)
            })
    }
}

/// One bounded refresh for a wake-up, or the periodic task when
/// `wake` is nil: one parallel round (chat list, pending approvals,
/// the named or cached chat's messages — the cold start's bet), no
/// retry loop, a 25-second bound, at most one follow-up read when
/// the list names a different main chat, as `fetchChatStart` does.
/// Only the main chat is cached (no per-conversation cache exists);
/// the list and approvals have no disk cache and are read for the
/// main pick, the named approval and reachability only. Unreachable
/// ends `.failed` with the old cache untouched.
@MainActor
public func runBackgroundRefresh(
    wake: BackgroundWake?, client: MaxClient, cacheStore: ChatCacheStore?
) async -> BackgroundRefreshResult {
    await runBackgroundRefresh(
        wake: wake, calls: .live(client), scope: client.pendingChatScope(),
        cacheStore: cacheStore)
}

@MainActor
func runBackgroundRefresh(
    wake: BackgroundWake?, calls: BackgroundRefreshCalls, scope: String,
    cacheStore: ChatCacheStore?
) async -> BackgroundRefreshResult {
    await withTaskGroup(of: BackgroundRefreshResult?.self) { group in
        group.addTask {
            await performBackgroundRefresh(
                wake: wake, calls: calls, scope: scope, cacheStore: cacheStore)
        }
        group.addTask { try? await Task.sleep(for: .seconds(25)); return nil }
        let first = await group.next() ?? nil
        group.cancelAll()
        return first ?? .failed
    }
}

@MainActor
private func performBackgroundRefresh(
    wake: BackgroundWake?, calls: BackgroundRefreshCalls, scope: String,
    cacheStore: ChatCacheStore?
) async -> BackgroundRefreshResult {
    // The cache, off the main actor; unreadable reads as none.
    let existing = await Task.detached(priority: .utility) {
        cacheStore.flatMap { (try? $0.load()) ?? nil }
    }.value
    let speculativeID = wake?.conversationID
        ?? (existing?.scope == scope ? existing?.conversationID : nil)
    async let listed = calls.conversations()
    async let pending = calls.pendingApprovalIDs()
    async let speculative = speculativeMessages(id: speculativeID, calls: calls)
    guard let conversations = try? await listed,
        let pendingIDs = try? await pending else { return .failed }
    let speculativeResult = await speculative
    let namedApprovalPending = wake?.event == .approval
        && wake?.approvalID.map({ pendingIDs.contains($0) }) == true
    guard let targetID = mainChatConversation(from: conversations)?.id else {
        return backgroundRefreshResult(
            reachedEngine: true, cacheChanged: false,
            namedApprovalPending: namedApprovalPending)
    }
    // The main chat's messages: the bet's, else the follow-up read.
    let messages: [MessageOut]
    if targetID == speculativeID, let speculativeResult {
        guard let fetched = try? speculativeResult.get() else { return .failed }
        messages = fetched
    } else if let fetched = try? await calls.messages(targetID) {
        messages = fetched
    } else { return .failed }
    let changed = cacheStore != nil && backgroundCacheChanged(
        existing: existing, scope: scope, conversationID: targetID,
        messages: messages)
    if changed, let cacheStore {
        let cache = ChatCache(
            version: ChatCache.currentVersion, scope: scope,
            conversationID: targetID, messages: messages, savedAt: .now)
        await cacheStore.enqueueMutation { saveChatCache(cache, to: cacheStore) }.value
    }
    return backgroundRefreshResult(
        reachedEngine: true, cacheChanged: changed,
        namedApprovalPending: namedApprovalPending)
}

private func speculativeMessages(
    id: String?, calls: BackgroundRefreshCalls
) async -> Result<[MessageOut], any Error>? {
    guard let id else { return nil }
    do { return .success(try await calls.messages(id)) }
    catch { return .failure(error) }
}
