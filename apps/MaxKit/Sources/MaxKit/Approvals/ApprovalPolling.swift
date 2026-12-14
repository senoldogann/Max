import Foundation

/// The pending approvals that are new since the last poll, in the order
/// maxd returned them (newest first).
///
/// The Mac app polls the pending list and notifies once per approval, so an
/// id the caller has already seen never comes back here, and an id repeated
/// inside one poll is reported once. Ids that left the pending list are not
/// the caller's to forget: it keeps every id it has seen, so an approval
/// that somehow reappears is still not new.
public func newPendingApprovals(
    seenIDs: Set<String>, pending: [Approval]
) -> [Approval] {
    var reported = seenIDs
    return pending.filter { approval in
        reported.insert(approval.id).inserted
    }
}

/// Whether an approval's notification may carry Allow and Deny actions,
/// or only opens the full card when tapped.
public enum ApprovalNotificationKind: Equatable, Sendable {
    case actionable
    case openOnly
}

/// The notification kind for a card presentation, as a pure function of
/// its detail rows. A shell command is chunked across `Command` /
/// `Command i/n` rows and a notification cannot show it whole, so such
/// an approval posts with no Allow or Deny action: a tap opens the
/// full card, and the owner never approves a command they have not
/// seen (review-424-r2).
public func approvalNotificationKind(
    details: [ApprovalDetail]?
) -> ApprovalNotificationKind {
    let hasCommandRow = (details ?? []).contains { detail in
        detail.label == "Command" || detail.label.hasPrefix("Command ")
    }
    return hasCommandRow ? .openOnly : .actionable
}
