import Foundation

/// A leading slash is only a typed skill at the literal start of an owner
/// draft. Prose and code elsewhere never go through the skill path.
enum SkillSlashDraft: Equatable, Sendable {
    case plain
    case command(slug: String, arguments: String, hasSeparator: Bool)
    case invalid

    init(_ draft: String) {
        let start = draft.unicodeScalars.drop(while: {
            CharacterSet.whitespacesAndNewlines.contains($0) || $0 == "\u{FEFF}"
        })
        guard start.first == "/" else { self = .plain; return }
        guard draft.first == "/" else { self = .invalid; return }
        let tail = draft.dropFirst()
        let slug = tail.prefix(while: { !$0.isWhitespace })
        let rest = tail.dropFirst(slug.count)
        guard slug.utf8.count <= 32, slug.utf8.allSatisfy(Self.slugByte),
              slug.first != "-"
        else { self = .invalid; return }
        self = .command(
            slug: String(slug),
            arguments: rest.trimmingCharacters(in: .whitespacesAndNewlines),
            hasSeparator: !rest.isEmpty
        )
    }

    var slug: String? {
        if case .command(let slug, _, _) = self { return slug }
        return nil
    }

    var arguments: String {
        if case .command(_, let arguments, _) = self { return arguments }
        return ""
    }

    var isSlashLeading: Bool { self != .plain }

    var pickerPrefix: String? {
        if case .command(let slug, _, false) = self { return slug }
        return nil
    }

    var runnableSlug: String? {
        guard let slug, slug.count >= 2, slug.last != "-" else { return nil }
        return slug
    }

    private static func slugByte(_ value: UInt8) -> Bool {
        (97...122).contains(value) || (48...57).contains(value) || value == 45
    }
}

/// Keep the suggestion panel small without clipping the underlying catalog.
/// More specific text can still find a skill beyond the first visible rows.
func skillPickerMatches(_ catalog: [SkillSummary], prefix: String) -> [SkillSummary] {
    Array(catalog.lazy.filter { $0.slug.hasPrefix(prefix) }.prefix(8))
}

struct PendingSkillInvocation: Codable, Equatable, Sendable {
    let skillID: String
    let revision: Int
    let arguments: String
}

/// These journal entries require the advertised, command-safe engine.
/// Literal slash text is an explicit choice, never an invocation fallback.
enum PendingSlashSend: Codable, Equatable, Sendable {
    case skill(PendingSkillInvocation)
    case literal
}

enum SkillDraftIssue: String, Codable, Equatable, Sendable {
    case changed
    case unavailable
}


enum PendingChatRoute: Equatable, Sendable {
    case skill(PendingSkillInvocation)
    case literal
    case queued
    case legacy
    /// A send claiming uploaded attachments: the create-message
    /// POST with the attachment ids and the stable message id,
    /// never the queued PUT or the legacy post, which would send
    /// the text without its files.
    case attachments
}

func pendingChatRoute(
    _ post: PendingChatSend, held: Set<UUID>, queueSupported: Bool, skillsSupported: Bool?,
    attachmentsSupported: Bool? = nil
) -> PendingChatRoute? {
    guard !isRecovered(post, held: held), post.phase != .review else { return nil }
    if post.hasAttachments {
        // Only an engine listing `attachments` may claim the ids:
        // an older one would ignore them and answer without the
        // files. Unknown holds the entry until a version answer;
        // known-absent is held for review by the session. A slash
        // send never carries attachments, so one that claims both
        // is not posted at all.
        guard post.slash == nil, attachmentsSupported == true,
            post.phase.mayPost(queueSupported: true)
        else { return nil }
        return .attachments
    }
    switch post.slash {
    case .skill(let invocation):
        return skillsSupported == true ? .skill(invocation) : nil
    case .literal:
        return skillsSupported == true ? .literal : nil
    case nil:
        // A pre-upgrade journal may contain raw slash text without an
        // owner's explicit literal choice. It must not reach an old CLI.
        guard !SkillSlashDraft(post.text).isSlashLeading,
              post.phase.mayPost(queueSupported: queueSupported) else { return nil }
        return queueSupported ? .queued : .legacy
    }
}

/// The route the flush may take now. An attachment post routes on
/// the `attachments` capability alone, independent of the queue:
/// before a version answer names the queue (`queueSupported` nil)
/// only it may go, never a legacy post chosen for want of an
/// answer.
func flushablePendingChatRoute(
    _ post: PendingChatSend, held: Set<UUID>, queueSupported: Bool?,
    skillsSupported: Bool?, attachmentsSupported: Bool?
) -> PendingChatRoute? {
    let route = pendingChatRoute(
        post, held: held, queueSupported: queueSupported ?? false,
        skillsSupported: skillsSupported, attachmentsSupported: attachmentsSupported
    )
    if queueSupported == nil, route != .attachments { return nil }
    return route
}
