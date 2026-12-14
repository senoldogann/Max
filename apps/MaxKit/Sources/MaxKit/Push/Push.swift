import Foundation

/// The APNs environment a device token belongs to, as maxd stores it with
/// the token (`PUT /v1/devices/me/push-token`): a Debug build's token only
/// works against the sandbox endpoint, a Release build's against production.
public enum PushEnvironment: String, Sendable {
    case sandbox
    case production
}

/// The environment for a build configuration, as a pure function of it:
/// Debug is sandbox, everything else is production.
public func pushEnvironment(isDebugBuild: Bool) -> PushEnvironment {
    isDebugBuild ? .sandbox : .production
}

/// A device token as the lowercase hex string maxd stores. An empty token
/// encodes to an empty string; the caller never sends one.
public func hexPushToken(_ token: Data) -> String {
    token.map { String(format: "%02x", $0) }.joined()
}

/// What one push is about, decoded from its payload.
///
/// The keys are the contract with maxd's push builder (task 85), fixed by
/// the lead in the post office decision on payload keys: every payload carries `kind`
/// (`approval`, `secret_request`, `run_finished`, `run_blocked`,
/// `run_failed` or `schedule_disabled`) at the top level, next to
/// `aps`; an approval also carries a string `approval_id` and `summary`,
/// and its `aps.category` is `APPROVAL`; the run kinds carry a string
/// `run_id`, and a finished run also the string `conversation_id` of the
/// chat it wrote to. A finished run's `aps.category` is `RUN_FINISHED`
/// while a blocked run's is `RUN_BLOCKED`, so the lock screen hides their
/// text behind the placeholder the app registered for each category. A
/// blocked run also carries an optional integer `resets_at`, the epoch
/// second its usage window resets, when the provider said so. A desktop
/// block never carries one. Decoding lives here alone, so a key change on
/// the engine side is a one-file change.
public enum PushKind: Equatable, Sendable {
    case approval(id: String, summary: String?)
    /// A secret card waits in a chat; tapping opens that chat. The
    /// payload names the site that asked and never carries a value.
    case secretRequest(conversationID: String?)
    /// A scheduled run finished; tapping it opens its home chat
    /// scrolled to that run (task 567). The run id is nil only from a
    /// payload that predates it, and the chat then opens at its end.
    case runFinished(conversationID: String, runID: String?)
    /// A run blocked on a used-up usage window: the reset second is nil
    /// when the provider did not say, or the block is a desktop one.
    /// The owner reads it from the blocked run's activity row, which
    /// formats the same reset from the feed; the push body stays the
    /// engine's text.
    case runBlocked(resetsAt: Int?)
    /// A scheduled run's first failure after a success.
    case runFailed
    /// Ten failures in a row switched the schedule off.
    case scheduleDisabled
}

/// Decodes a notification's user info into its kind, or nil when the
/// payload is not one of maxd's pushes. `kind` is always present in
/// the contract, so a payload with the `APPROVAL` category but no `kind`
/// is nil, not an approval. An approval without a string id is not
/// actionable and decodes to nil: approval ids are strings everywhere
/// else, and accepting a number would hide an engine bug. A finished run
/// without a string `conversation_id` is nil the same way: maxd has sent
/// it with every finished-run push since the first one.
public nonisolated func pushKind(userInfo: [String: Any]) -> PushKind? {
    switch userInfo["kind"] as? String {
    case "run_finished":
        return finishedKind(userInfo: userInfo)
    case "run_blocked":
        return .runBlocked(resetsAt: userInfo["resets_at"] as? Int)
    case "run_failed":
        return .runFailed
    case "schedule_disabled":
        return .scheduleDisabled
    case "approval":
        return approvalKind(userInfo: userInfo)
    case "secret_request":
        return .secretRequest(conversationID: userInfo["conversation_id"] as? String)
    default:
        return nil
    }
}

private nonisolated func finishedKind(userInfo: [String: Any]) -> PushKind? {
    guard let id = userInfo["conversation_id"] as? String, !id.isEmpty else { return nil }
    let runID = (userInfo["run_id"] as? String).flatMap { $0.isEmpty ? nil : $0 }
    return .runFinished(conversationID: id, runID: runID)
}

private nonisolated func approvalKind(userInfo: [String: Any]) -> PushKind? {
    guard let id = userInfo["approval_id"] as? String, !id.isEmpty else { return nil }
    return .approval(id: id, summary: userInfo["summary"] as? String)
}

/// How a push that arrives while the app is in front is presented.
public enum PushPresentation: Equatable, Sendable {
    /// The usual banner (and list entry and sound).
    case banner
    /// No banner: the push is about the chat already on screen, so the
    /// chat refreshes instead and the reply simply appears in it.
    case refreshOpenChat
}

/// The presentation of one push, as a pure function of its kind and the
/// conversation on screen (nil when no chat is showing). A reply or
/// run-finished push about the open chat refreshes it instead of
/// bannering over it (task 229); an approval always banners, because
/// the owner must act on it, and so does everything else, including a
/// payload that does not decode.
public func pushPresentation(
    kind: PushKind?, openConversationID: String?
) -> PushPresentation {
    guard case .runFinished(let conversationID, _) = kind,
        let openConversationID, conversationID == openConversationID
    else { return .banner }
    return .refreshOpenChat
}
