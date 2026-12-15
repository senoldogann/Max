import Foundation
#if os(iOS)
    import UserNotifications
#endif

/// The local notification an answer tapped on an approval notification
/// earns when sending it fails, decided here as a pure function of the
/// error so the app adapter only posts what this returns. Without it the
/// owner would see nothing while the run kept waiting until the card
/// expired.
public enum ApprovalDecisionFailureNotice: Equatable, Sendable {
    /// A 426 refused the answer: one side speaks another API version.
    /// The body is the same update-needed sentence the screens show,
    /// naming the side to update. On the iPhone tapping opens Approvals
    /// through the version gate (`updateNoticeTapAction`); on the Mac it
    /// reconnects, and the queued answer goes out on the next poll.
    case updateNeeded(side: UpdateSide)
    /// The answer could not be sent for any other reason. Tapping opens
    /// Approvals, where the approval still waits for the owner.
    case couldNotSend

    /// The notification's title in one locale.
    public func title(locale: Locale) -> String {
        String(
            localized: LocalizedStringResource(
                "Your answer didn’t reach Max", table: "Push", locale: locale, bundle: .module
            )
        )
    }

    /// The notification's body in one locale.
    public func body(locale: Locale) -> String {
        switch self {
        case .updateNeeded(let side):
            return updateNeededMessage(side: side, locale: locale)
        case .couldNotSend:
            return String(
                localized: LocalizedStringResource(
                    "Max couldn’t send your answer. Open Max to answer.", table: "Push",
                    locale: locale,
                    bundle: .module
                )
            )
        }
    }

    /// The user info the posted notification carries, so its tap decodes
    /// through `pushKind(userInfo:)` like every other notification.
    public func userInfo(approvalID: String) -> [String: String] {
        switch self {
        case .updateNeeded(let side):
            return [
                "kind": "approval_decision_update_needed",
                "approval_id": approvalID,
                "update_side": side == .app ? "app" : "mac",
            ]
        case .couldNotSend:
            return [
                "kind": "approval_decision_failed",
                "approval_id": approvalID,
            ]
        }
    }

    /// The request identifier for one approval's notice: stable per
    /// approval, so a second failed answer replaces the first notice
    /// instead of stacking another one beside it.
    public func requestIdentifier(approvalID: String) -> String {
        approvalDecisionFailureNoticeIdentifier(approvalID: approvalID)
    }
}

/// The notice one failed notification answer earns, or nil when the
/// owner needs no notice: a 409 means the approval is no longer
/// pending (decided on another device, or it timed out), so the run is
/// not waiting on this answer and a "could not send" notice would send
/// the owner to an Approvals list with nothing to answer. A device
/// proof failure is the caller's to show: it already opens Approvals
/// in the foreground app. Everything else reaches the owner, never
/// only a log line.
public func approvalDecisionFailureNotice(
    for error: Error
) -> ApprovalDecisionFailureNotice? {
    if error is DeviceProofFailure {
        return nil
    }
    guard let clientError = error as? MaxClientError else {
        return .couldNotSend
    }
    switch clientError {
    case .updateNeeded(let body):
        return .updateNeeded(
            side: updateNeededSide(body: body, client: .current)
        )
    case .http(let statusCode, let body):
        if statusCode == 426 {
            return .updateNeeded(
                side: updateNeededSide(body: body, client: .current)
            )
        }
        if statusCode == 409 {
            return nil
        }
        return .couldNotSend
    case .tailnetUnreachable, .invalidResponse, .invalidURL,
        .decodingFailed, .streamEndedEarly, .policy, .deviceTokenRejected:
        return .couldNotSend
    }
}

/// The request identifier of one approval's failed-answer notice: stable
/// per approval, so a repeated failure replaces the notice instead of
/// stacking, and a later decision can take it down by name.
public func approvalDecisionFailureNoticeIdentifier(approvalID: String) -> String {
    "approval-decision-failed-\(approvalID)"
}

/// Which delivered notices to take down when the Approvals list loads:
/// the failed-answer notices of approvals that are no longer pending.
/// Other notifications are never named, and a still-pending approval
/// keeps its notice. A pending page as long as its limit may have left
/// pending approvals out, so it names nothing: the list is not known to
/// be complete. Pure, so the rule is tested without a notification center.
public func staleApprovalDecisionNoticeIdentifiers(
    pendingApprovalIDs: [String], pendingLimit: Int, deliveredIdentifiers: [String]
) -> [String] {
    guard pendingApprovalIDs.count < pendingLimit else { return [] }
    let pending = Set(pendingApprovalIDs.map(approvalDecisionFailureNoticeIdentifier))
    return deliveredIdentifiers.filter {
        $0.hasPrefix("approval-decision-failed-") && !pending.contains($0)
    }
}

/// Of the approval ids the Mac notifier remembers (its banners, its
/// failure notices, the ids it has seen), the ones no longer pending,
/// which a poll takes down or forgets. The same rule as
/// `staleApprovalDecisionNoticeIdentifiers`: a pending page as long as its
/// limit may have left pending approvals out, so it names nothing.
public func decidedApprovalIDs(
    remembered: Set<String>, pendingApprovalIDs: [String], pendingLimit: Int
) -> Set<String> {
    guard pendingApprovalIDs.count < pendingLimit else { return [] }
    return remembered.subtracting(pendingApprovalIDs)
}

/// Takes one approval's failed-answer notice down: the approval was
/// decided successfully, from any path, so the notice saying the
/// answer could not be sent is no longer true.
/// The notice is an iOS local notification; on the Mac there is none
/// to take down.
public func removeApprovalDecisionFailureNotice(approvalID: String) {
    #if os(iOS)
        let identifier = approvalDecisionFailureNoticeIdentifier(approvalID: approvalID)
        let center = UNUserNotificationCenter.current()
        center.removeDeliveredNotifications(withIdentifiers: [identifier])
        center.removePendingNotificationRequests(withIdentifiers: [identifier])
    #endif
}

/// Takes down the failed-answer notices of approvals that are no
/// longer pending, when the Approvals list loads: an approval decided on
/// another device, or one that timed out, leaves no notice behind
/// sending the owner to an empty list. `pendingLimit` is the limit the
/// pending page was asked with.
public func removeStaleApprovalDecisionFailureNotices(
    pendingApprovalIDs: [String], pendingLimit: Int
) async {
    #if os(iOS)
        let center = UNUserNotificationCenter.current()
        let delivered = await center.deliveredNotifications()
        let stale = staleApprovalDecisionNoticeIdentifiers(
            pendingApprovalIDs: pendingApprovalIDs,
            pendingLimit: pendingLimit,
            deliveredIdentifiers: delivered.map(\.request.identifier)
        )
        if !stale.isEmpty {
            center.removeDeliveredNotifications(withIdentifiers: stale)
            center.removePendingNotificationRequests(withIdentifiers: stale)
        }
    #endif
}

/// What a failed notification decision means for the Mac notifier, which
/// can do more than post the notice: it queues a decision maxd never
/// heard and opens the Approvals panel for a proof failure. The iPhone
/// posts `approvalDecisionFailureNotice(for:)` instead, because a blind
/// retry there could answer an approval that was already decided.
public enum ApprovalDecisionFailureOutcome: Equatable, Sendable {
    /// maxd could not be reached: queue the decision and send it after
    /// the next successful poll. The answer is not lost; the open-Max
    /// notice is posted once, when it queues, not on every retry.
    case queueForReconnect
    /// The device proof failed: the approval stays pending, and the
    /// owner decides in the Approvals panel, which opens beside the
    /// open-Max notice.
    case openApprovalsPanel
    /// The approval was already decided (409), on another device or by
    /// expiring: nothing to tell the owner, and no notice.
    case alreadyDecided
    /// maxd refused the decision: post this notice.
    case postNotice(ApprovalDecisionFailureNotice)
}

/// Sorts one failed notification decision into the Mac notifier's
/// outcome: a connection error queues, a device proof failure (the
/// flow's own error or an unconverted 403 proof refusal) opens the
/// panel, a 409 is already decided, and every other refusal posts the
/// notice `approvalDecisionFailureNotice(for:)` builds.
public func approvalDecisionFailureOutcome(
    for error: Error
) -> ApprovalDecisionFailureOutcome {
    if isConnectionError(error) {
        return .queueForReconnect
    }
    if error is DeviceProofFailure {
        return .openApprovalsPanel
    }
    if let clientError = error as? MaxClientError {
        if case .http(409, _) = clientError {
            return .alreadyDecided
        }
        // A proof refusal the flow did not convert, typed or as the
        // approval route's raw 403: the approval stays pending and the
        // panel is where it is answered.
        if let reason = DeviceProofFlow.refusalReason(clientError),
            reason == .needsDeviceProof || reason == .needsDeviceKey
        {
            return .openApprovalsPanel
        }
    }
    // The notice builder answers nil only for a device proof failure
    // and a 409, both sorted above.
    guard let notice = approvalDecisionFailureNotice(for: error) else {
        return .alreadyDecided
    }
    return .postNotice(notice)
}
