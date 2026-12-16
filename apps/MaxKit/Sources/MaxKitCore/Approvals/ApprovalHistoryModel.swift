import Foundation

/// How one approval-history status reads without color alone (task 859):
/// a shape beside its word, so allowed, denied and expired stay apart
/// for a reader who cannot tell the colors apart. The word is a
/// localization key and its table; the view layer resolves it, because
/// MaxKitCore carries no string catalogs.
public struct ApprovalHistoryStatusMark: Equatable, Sendable {
    public enum Shape: Equatable, Sendable {
        /// Allowed: a filled circle.
        case filledCircle
        /// Denied: a filled diamond.
        case filledDiamond
        /// Expired: a dashed hollow ring.
        case dashedRing
        /// Pending or unknown: a plain hollow circle.
        case hollowCircle
    }

    public var shape: Shape
    /// The status word's localization key, as the row presentation
    /// already names it.
    public var wordKey: String
    /// The string table `wordKey` lives in.
    public var wordTable: String

    public init(status: ApprovalStatus) {
        switch status {
        case .allowed:
            shape = .filledCircle
            wordKey = "Allowed"
            wordTable = "Shared"
        case .denied:
            shape = .filledDiamond
            wordKey = "Denied"
            wordTable = "Shared"
        case .expired:
            shape = .dashedRing
            wordKey = "Expired"
            wordTable = "Shared"
        case .pending:
            shape = .hollowCircle
            wordKey = "Pending"
            wordTable = "Approvals"
        case .unknown:
            shape = .hollowCircle
            wordKey = "Unknown"
            wordTable = "Shared"
        }
    }
}

/// One row of the approval history: a single approval, or a run of
/// identical consecutive approvals collapsed behind a "×N" badge
/// (task 859). The newest approval speaks for the row; expanding the
/// row lists every approval in the run, newest first.
public struct ApprovalHistoryGroup: Equatable, Sendable, Identifiable {
    public var approvals: [Approval]

    public init(approvals: [Approval]) {
        self.approvals = approvals
    }

    /// The newest approval of the run, the one the collapsed row draws.
    public var representative: Approval? { approvals.first }

    public var id: String { representative?.id ?? "" }

    public var count: Int { approvals.count }

    /// The "×N" badge text, nil for a single approval.
    public var badgeText: String? {
        count > 1 ? "×\(count)" : nil
    }
}

/// One day of the approval history: its start-of-day in the caller's
/// calendar and the rows that fall on it, newest first. A nil day
/// holds approvals whose stamps did not parse, so no day is invented
/// for them.
public struct ApprovalHistoryDaySection: Equatable, Sendable, Identifiable {
    public var day: Date?
    public var groups: [ApprovalHistoryGroup]

    public init(day: Date?, groups: [ApprovalHistoryGroup]) {
        self.day = day
        self.groups = groups
    }

    public var id: String {
        day.map { iso8601UTCString($0) } ?? "undated"
    }
}

/// The approval history as day sections of grouped rows (task 859).
///
/// The input keeps its order (newest first, as the merged history
/// arrives): a section opens whenever the day changes, and identical
/// consecutive approvals inside one day collapse into one group.
/// Identical means the row would read the same — same status, tool,
/// category, title and its arguments, summary, source and detail
/// rows — so two approvals that differ in anything the row or its
/// detail shows never hide behind one badge. A run never crosses a
/// day boundary: the same approval asked again tomorrow is its own
/// row under tomorrow.
public func approvalHistorySections(
    _ approvals: [Approval], calendar: Calendar
) -> [ApprovalHistoryDaySection] {
    var sections: [ApprovalHistoryDaySection] = []
    for approval in approvals {
        let day = approvalHistoryDate(approval).map { calendar.startOfDay(for: $0) }
        if sections.last?.day != day || sections.isEmpty {
            sections.append(ApprovalHistoryDaySection(day: day, groups: []))
        }
        let lastIndex = sections.count - 1
        if let lastGroup = sections[lastIndex].groups.last,
            let representative = lastGroup.representative,
            approvalHistoryKey(representative) == approvalHistoryKey(approval)
        {
            sections[lastIndex].groups[sections[lastIndex].groups.count - 1]
                .approvals.append(approval)
        } else {
            sections[lastIndex].groups.append(ApprovalHistoryGroup(approvals: [approval]))
        }
    }
    return sections
}

/// When a history row says it happened: the decision time once it is
/// decided, the time it was asked while it is pending. Nil when maxd
/// sent a time that does not parse.
public func approvalHistoryDate(_ approval: Approval) -> Date? {
    parseISO8601Date(approval.decidedAt ?? approval.createdAt)
}

/// Everything a history row and its detail read from an approval,
/// flattened for equality: two approvals with the same key are the
/// same row said twice.
private func approvalHistoryKey(_ approval: Approval) -> [String] {
    var key = [
        approval.status.rawValue,
        approval.tool,
        approval.category.rawValue,
        approval.categories.map(\.rawValue).joined(separator: ","),
        approval.summary,
        approval.conversationID ?? "",
        approval.conversationTitle ?? "",
        approval.scheduleID ?? "",
        approval.titleKey?.rawValue ?? "",
        approval.icon?.rawValue ?? "",
    ]
    let args = approval.titleArgs ?? ApprovalTitleArgs()
    key += [args.site, args.app, args.control, args.goal, args.file]
    for detail in approval.details ?? [] {
        key += [detail.label, detail.value, detail.sensitive ? "1" : "0", detail.kind ?? ""]
    }
    return key
}
