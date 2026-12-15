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
/// or offers only Open and Deny, so the full card is read before Allow.
public enum ApprovalNotificationKind: Equatable, Sendable {
    case actionable
    case openOnly
}

/// The notification kind for a card presentation, as a pure function of
/// its detail rows. A shell command is chunked across `command`-kind
/// rows and a notification cannot show it whole, so such an approval
/// posts with Open and Deny only, no Allow (the same open category the
/// stored-text cards of task 319 use): the owner never approves a
/// command they have not seen
/// (review-424-r2). The row kind is the explicit engine field, never
/// the English label, and missing details fail closed: an approval
/// whose card cannot be read offers no Allow either (review-424-r3).
/// Only a card whose rows are all explicitly plain `detail` rows is
/// actionable: a missing or unknown kind (an older or newer engine)
/// fails closed too (review-424-r4).
public func approvalNotificationKind(
    details: [ApprovalDetail]?, fullText: [ApprovalFullTextRow]? = nil
) -> ApprovalNotificationKind {
    guard let details else { return .openOnly }
    // Verbatim text (task 361) is read on the card, never allowed from
    // the notification summary alone.
    if let fullText, !fullText.isEmpty { return .openOnly }
    return details.allSatisfy { $0.kind == "detail" } ? .actionable : .openOnly
}
