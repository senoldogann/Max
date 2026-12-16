import Foundation

/// The owner's answer on an approval card. `alwaysAllowSite` allows
/// this once and stores the per-site Web rule the card offered (task
/// 246); it is only offered when the card carries the exact
/// `scheme://host`, and the engine revalidates that offer at decide
/// time, so choosing it on a card without one stores nothing.
/// `allowForRun` is the run grant (task 392): it sends the `run` scope,
/// and every other answer leaves the scope to `approvalDecisionScope`
/// (this step only where the card offered one, nothing otherwise).
public enum ApprovalCardDecision: Equatable, Sendable {
    case allow
    case allowForRun
    case alwaysAllowSite
    case deny

    public var allow: Bool { self != .deny }
    public var alwaysAllowSite: Bool { self == .alwaysAllowSite }
    public var scope: ApprovalScope? { self == .allowForRun ? .run : nil }
}

/// Whether an approval covering these categories may be allowed from this
/// build: false when the primary category or any covered category is one
/// this build does not know. Such an approval offers Deny only, on every
/// surface that can start an allow: the chat card, the approvals lists, the
/// Mac notification and the Allow action of a Mac or iPhone notification.
/// The owner cannot allow an action the app cannot describe; updating the
/// app makes the category known and brings Allow back.
///
/// The one implementation of the rule. `approvalOffersAllow` reads it for
/// the approval routes' `Approval` and the chat's `ChatApproval`.
public func approvalCategoriesOfferAllow(
    category: ApprovalCategory, categories: [ApprovalCategory]
) -> Bool {
    !category.isUnknown && !categories.contains(where: \.isUnknown)
}

/// How far an allow reaches (task 392), mirroring the engine's
/// `ApprovalScope`: this step only, or Mac control for the whole run.
public enum ApprovalScope: String, Codable, Equatable, Sendable {
    case once
    case run
}

/// The scope a decision sends, or nil to leave the field out (task 392).
/// Scope rides only an allow on a card the engine offered it on: an
/// older engine never offers it, so the body stays byte-identical to
/// before the field existed, and a deny never carries one. An offered
/// allow with no scope named is this step only.
public func approvalDecisionScope(
    offered: Bool, allow: Bool, requested: ApprovalScope?
) -> ApprovalScope? {
    guard offered, allow else { return nil }
    return requested ?? .once
}

/// Whether one approval from the approval routes may be allowed from this
/// build. Its `categories` is never empty (an empty or missing array reads
/// as `[category]`), so the primary category always counts.
public func approvalOffersAllow(_ approval: Approval) -> Bool {
    approvalCategoriesOfferAllow(category: approval.category, categories: approval.categories)
}

/// Whether one chat approval card may be allowed from this build.
public func approvalOffersAllow(_ approval: ChatApproval) -> Bool {
    approvalCategoriesOfferAllow(category: approval.category, categories: approval.categories)
}

/// What to do with an Allow tapped on a notification, decided against the
/// pending approvals just read from maxd.
public enum NotificationAllowDecision: Equatable, Sendable {
    /// Send the allow. Also the answer for an approval that is no longer in
    /// the pending list: maxd then answers that it is no longer pending.
    case send
    /// Send nothing and open the approvals screen: the approval is pending
    /// and covers categories this build does not know, carried as their raw
    /// wire values for the log line.
    case refuse(unknownCategories: [String])
}

/// Decides an Allow that arrived from a notification action. The adapter
/// reads the pending approvals first; a failed read is the adapter's to
/// report and never reaches here as "offers Allow". A Deny never comes
/// here: it is always sent.
public func notificationAllowDecision(
    approvalID: String, pending: [Approval]
) -> NotificationAllowDecision {
    guard let approval = pending.first(where: { $0.id == approvalID }),
        !approvalOffersAllow(approval)
    else { return .send }
    return .refuse(unknownCategories: unknownCategoryValues(approval))
}

/// The raw values of the unknown categories an approval covers, primary
/// first, each once.
private func unknownCategoryValues(_ approval: Approval) -> [String] {
    let raws = ([approval.category] + approval.categories)
        .filter(\.isUnknown)
        .map(\.rawValue)
    return raws.enumerated().compactMap { index, raw in
        raws.firstIndex(of: raw) == index ? raw : nil
    }
}

/// How many pending approvals a notification's Allow reads to find its
/// approval: maxd's largest page, so the approval is found even when many
/// wait.
public let notificationAllowLookupLimit = 100
