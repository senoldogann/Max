import Foundation

/// How one approval row draws itself: the status words, their color and the
/// category glyph.
public struct ApprovalRowPresentation: Equatable, Sendable {
    public var statusText: String
    public var statusColor: MaxTheme.ColorToken
    public var icon: MaxIcon

    public init(statusText: String, statusColor: MaxTheme.ColorToken, icon: MaxIcon) {
        self.statusText = statusText
        self.statusColor = statusColor
        self.icon = icon
    }
}

/// The glyph of one risky-action category, shared by the chat card and the lists.
public func approvalCategoryIcon(_ category: ApprovalCategory) -> MaxIcon {
    switch category {
    case .payment: return .wallet
    case .send: return .send
    case .delete: return .fileText
    case .systemSettings: return .settings
    }
}

/// The presentation of one approval row. A pending row is still the owner's
/// to decide, so it carries the waiting tint; history reads by its outcome.
public func approvalRowPresentation(for approval: Approval) -> ApprovalRowPresentation {
    let statusText: String
    let statusColor: MaxTheme.ColorToken
    switch approval.status {
    case .pending:
        statusText = String(localized: "Pending", bundle: .module)
        statusColor = .badgeYellow
    case .allowed:
        statusText = String(localized: "Allowed", bundle: .module)
        statusColor = .statusGreen
    case .denied:
        statusText = String(localized: "Denied", bundle: .module)
        statusColor = .destructive
    case .expired:
        statusText = String(localized: "Expired", bundle: .module)
        statusColor = .textTertiary
    }
    return ApprovalRowPresentation(
        statusText: statusText,
        statusColor: statusColor,
        icon: approvalCategoryIcon(approval.category)
    )
}

/// The decided approvals of every status merged into one history, newest first.
///
/// Each status list arrives newest first on its own; the merge sorts by the
/// decision time, falling back to the creation time, so an approval decided
/// late sits above one asked later but settled earlier. Equal times keep a
/// stable order by id, newest id first.
public func mergedApprovalHistory(_ groups: [[Approval]]) -> [Approval] {
    groups.flatMap { $0 }.sorted { lhs, rhs in
        let left = approvalDisplayDate(lhs)
        let right = approvalDisplayDate(rhs)
        if left != right {
            return (left ?? .distantPast) > (right ?? .distantPast)
        }
        return lhs.id > rhs.id
    }
}

/// When an approval row says it happened: the decision time once it is
/// decided, the time it was asked while it is pending. Nil when maxd sent a
/// time that does not parse, so the row shows no time instead of a wrong one.
public func approvalDisplayDate(_ approval: Approval) -> Date? {
    try? isoDate(approval.decidedAt ?? approval.createdAt)
}

/// The approval mode a conversation carries, or nil when an older maxd sent
/// none or a value this build does not know.
public func conversationApprovalMode(_ conversation: ConversationOut) -> ApprovalMode? {
    conversation.approvalMode.flatMap(ApprovalMode.init(rawValue:))
}
