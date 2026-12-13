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
/// (`approval`, `run_finished`, `run_blocked`, `run_failed` or
/// `schedule_disabled`) at the top level, next to
/// `aps`; an approval also carries a string `approval_id` and `summary`,
/// and its `aps.category` is `APPROVAL`; the run kinds carry a string
/// `run_id`, and a finished run's `aps.category` is `RUN_FINISHED` while
/// a blocked run's is `RUN_BLOCKED`, so the lock screen hides their text
/// behind the placeholder the app registered for each category.
/// Decoding lives here alone, so a key change on the engine
/// side is a one-file change.
///
/// Two kinds are the app's own local notifications, never maxd pushes:
/// an answer tapped on an approval notification that could not be sent
/// (`approval_decision_failed`), and one a 426 refused because a side is
/// outdated (`approval_decision_update_needed`, with `update_side` of
/// `app` or `mac`). Both carry the `approval_id` they answer for.
public enum PushKind: Equatable, Sendable {
    case approval(id: String, summary: String?)
    case runFinished
    case runBlocked
    /// A scheduled run's first failure after a success.
    case runFailed
    /// Ten failures in a row switched the schedule off.
    case scheduleDisabled
    /// The owner's notification answer could not be sent; tapping opens
    /// Approvals, where the approval still waits.
    case approvalDecisionFailed(id: String)
    /// A 426 refused the owner's notification answer; tapping reconnects
    /// through the version gate and opens Approvals, so the update
    /// screen shows only when it is still true (task 390 round 2).
    case approvalDecisionUpdateNeeded(id: String, side: UpdateSide)
}

/// Decodes a notification's user info into its kind, or nil when the
/// payload is not one of maxd's pushes. `kind` is always present in
/// the contract, so a payload with the `APPROVAL` category but no `kind`
/// is nil, not an approval. An approval without a string id is not
/// actionable and decodes to nil: approval ids are strings everywhere
/// else, and accepting a number would hide an engine bug.
public nonisolated func pushKind(userInfo: [String: Any]) -> PushKind? {
    switch userInfo["kind"] as? String {
    case "run_finished":
        return .runFinished
    case "run_blocked":
        return .runBlocked
    case "run_failed":
        return .runFailed
    case "schedule_disabled":
        return .scheduleDisabled
    case "approval":
        return approvalKind(userInfo: userInfo)
    case "approval_decision_failed":
        guard let id = approvalID(userInfo: userInfo) else { return nil }
        return .approvalDecisionFailed(id: id)
    case "approval_decision_update_needed":
        guard let id = approvalID(userInfo: userInfo) else { return nil }
        switch userInfo["update_side"] as? String {
        case "app":
            return .approvalDecisionUpdateNeeded(id: id, side: .app)
        case "mac":
            return .approvalDecisionUpdateNeeded(id: id, side: .mac)
        default:
            return nil
        }
    default:
        return nil
    }
}

private nonisolated func approvalID(userInfo: [String: Any]) -> String? {
    guard let id = userInfo["approval_id"] as? String, !id.isEmpty else { return nil }
    return id
}

private nonisolated func approvalKind(userInfo: [String: Any]) -> PushKind? {
    guard let id = approvalID(userInfo: userInfo) else { return nil }
    return .approval(id: id, summary: userInfo["summary"] as? String)
}

/// Where tapping a notification takes the owner, decided here as a pure
/// function of its kind so the app adapter only opens what this returns.
public enum PushDestination: Equatable, Sendable {
    /// The profile sheet on its Approvals segment.
    case approvals
    /// The Feed tab.
    case feed
    /// The profile sheet on its Activity segment.
    case activity
    /// The profile sheet on its Schedules segment.
    case schedules
    /// Approvals, after the same reconnect and version gate "Try again"
    /// uses: a tap on the notice that a 426 refused the owner's answer
    /// must not force the update-needed state, because an old notice
    /// tapped after the owner updated would drop every session on a
    /// phone and Mac that match (task 390 round 2). On a cold launch
    /// the gate has already run, so the tap opens Approvals directly.
    case approvalsAfterReconnect
}

/// The destination a tapped notification of this kind opens.
public func pushDestination(for kind: PushKind) -> PushDestination {
    switch kind {
    case .approval, .approvalDecisionFailed:
        return .approvals
    case .runFinished:
        return .feed
    case .runBlocked, .runFailed:
        return .activity
    case .scheduleDisabled:
        return .schedules
    case .approvalDecisionUpdateNeeded:
        return .approvalsAfterReconnect
    }
}
