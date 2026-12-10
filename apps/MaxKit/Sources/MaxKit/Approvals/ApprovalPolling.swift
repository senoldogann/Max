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
