import Foundation

/// What Max did, as `GET /v1/activity` names it. Mirrors the engine's `ActivityKind`.
public enum ActivityKind: String, Codable, CaseIterable, Sendable {
    case chat
    case scheduled
    case interrupted
    case failed
}

/// The glyph the engine gives an activity item. Mirrors the engine's `ActivityIcon`.
public enum ActivityIcon: String, Codable, CaseIterable, Sendable {
    case chat
    case clock
    case alert
}

/// What state a row is in: waiting for the owner's decision, or the run's
/// outcome once it ends. Mirrors the engine's `ActivityState`.
public enum ActivityState: String, Codable, CaseIterable, Sendable {
    case waiting
    case finished
    case failed
    case interrupted
}

/// The catalog table the action words live in: `ActivityActions.xcstrings`,
/// so the Activity strings stay together instead of spreading through the
/// shared `Localizable.xcstrings`.
let activityActionsTable = "ActivityActions"

/// What Max did in one run, as `GET /v1/activity` names it. Mirrors the
/// engine's `ActivityActionKind`.
///
/// The set is closed: the engine never sends a tool id, so a row can show
/// words in every language instead of code. A kind this app does not know
/// fails decoding, the same way the other closed sets do.
public enum ActivityActionKind: String, Codable, CaseIterable, Sendable {
    case browsedWeb = "browsed_web"
    case usedMac = "used_mac"
    case readGoals = "read_goals"
    case updatedGoals = "updated_goals"
    case updatedMemory = "updated_memory"
    case replied
}

/// What a row's title is: the run's prompt, or one of the engine's own
/// fallbacks. Mirrors the engine's `ActivityTitleKind`.
public enum ActivityTitleKind: String, Codable, CaseIterable, Sendable {
    case prompt
    case scheduled
    case chat
    case restarted
    case memoryTidy = "memory_tidy"
}

/// Why an activity row could not be read.
public enum ActivityMappingError: Error, Equatable {
    case unknownKind(String)
    case unknownIcon(String)
    case unknownState(String)
    case unknownTitleKind(String)
    case unknownAction(String)
    case missingApprovalSummary(String)
    case invalidDate(String)
}

extension ActivityMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .unknownKind(let kind):
            return String(localized: "the activity feed returned an unknown kind: \(kind)", bundle: .module)
        case .unknownIcon(let icon):
            return String(localized: "the activity feed returned an unknown icon: \(icon)", bundle: .module)
        case .unknownState(let state):
            return String(localized: "the activity feed returned an unknown state: \(state)", bundle: .module)
        case .unknownTitleKind(let kind):
            return String(localized: "the activity feed returned an unknown title kind: \(kind)", bundle: .module)
        case .unknownAction(let action):
            return String(
                localized: "the activity feed returned an unknown action: \(action)",
                table: activityActionsTable,
                bundle: .module
            )
        case .missingApprovalSummary(let id):
            return String(
                localized: "the activity feed returned a waiting row without its approval summary: \(id)",
                bundle: .module
            )
        case .invalidDate(let time):
            return String(localized: "the activity feed returned an invalid time: \(time)", bundle: .module)
        }
    }
}

/// One activity timeline row: what Max did in one finished run.
///
/// Mirrors the engine's `ActivityItemOut` exactly. The wire names are snake case,
/// and a kind, icon, state or title kind this app does not know fails decoding with
/// `ActivityMappingError` instead of falling back to a guess. `approvalID`
/// names the approval a waiting run asked for, so the row can open it; every
/// other row carries nil, and an older maxd sends no key at all. `state`
/// says what the row is, so a waiting row is told from a finished one of
/// the same kind, and `approvalSummary` carries the raw approval summary
/// without the English prefix in `detail`, so the row can format its own
/// localized prefix around it; every other row carries nil. `titleKind`
/// says what `title` is: the run's prompt, or one of the engine's own
/// fallbacks, so the row can format the fallbacks from the catalog instead
/// of showing the English text the engine kept for older clients.
public struct ActivityItem: Identifiable, Equatable, Sendable {
    public var id: String
    public var conversationID: String
    public var kind: ActivityKind
    public var title: String
    public var titleKind: ActivityTitleKind
    public var detail: String
    public var icon: ActivityIcon
    public var time: Date
    public var approvalID: String?
    public var state: ActivityState
    public var approvalSummary: String?
    public var engineTitleKind: ConversationTitleKind? = nil
    public var errorCode: RunErrorCode? = nil
    public var errorDetail: RunErrorDetail? = nil
    /// What Max did, in words' worth of kinds: the row's title. Empty for a
    /// waiting, failed or interrupted row, and for an older maxd that sends
    /// no `actions` key at all; those rows keep `title` as their title.
    public var actions: [ActivityActionKind] = []

    public init(
        id: String,
        conversationID: String,
        kind: ActivityKind,
        title: String,
        titleKind: ActivityTitleKind,
        detail: String,
        icon: ActivityIcon,
        time: Date,
        approvalID: String?,
        state: ActivityState,
        approvalSummary: String?
    ) {
        self.id = id
        self.conversationID = conversationID
        self.kind = kind
        self.title = title
        self.titleKind = titleKind
        self.detail = detail
        self.icon = icon
        self.time = time
        self.approvalID = approvalID
        self.state = state
        self.approvalSummary = approvalSummary
    }

    enum CodingKeys: String, CodingKey {
        case id
        case conversationID = "conversation_id"
        case kind
        case title
        case titleKind = "title_kind"
        case detail
        case icon
        case time
        case approvalID = "approval_id"
        case state
        case approvalSummary = "approval_summary"
        case engineTitleKind = "engine_title_kind"
        case errorCode = "error_code"
        case errorDetail = "error_detail"
        case actions
    }
}

extension ActivityItem: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawKind = try container.decode(String.self, forKey: .kind)
        guard let kind = ActivityKind(rawValue: rawKind) else {
            throw ActivityMappingError.unknownKind(rawKind)
        }
        let rawIcon = try container.decode(String.self, forKey: .icon)
        guard let icon = ActivityIcon(rawValue: rawIcon) else {
            throw ActivityMappingError.unknownIcon(rawIcon)
        }
        let rawState = try container.decode(String.self, forKey: .state)
        guard let state = ActivityState(rawValue: rawState) else {
            throw ActivityMappingError.unknownState(rawState)
        }
        let rawTitleKind = try container.decode(String.self, forKey: .titleKind)
        guard let titleKind = ActivityTitleKind(rawValue: rawTitleKind) else {
            throw ActivityMappingError.unknownTitleKind(rawTitleKind)
        }
        let id = try container.decode(String.self, forKey: .id)
        let approvalSummary = try container.decodeIfPresent(String.self, forKey: .approvalSummary)
        if state == .waiting && approvalSummary == nil {
            // The row would otherwise show the engine's English sentence.
            throw ActivityMappingError.missingApprovalSummary(id)
        }
        let rawTime = try container.decode(String.self, forKey: .time)
        let time: Date
        do {
            time = try isoDate(rawTime)
        } catch {
            throw ActivityMappingError.invalidDate(rawTime)
        }
        self.init(
            id: id,
            conversationID: try container.decode(String.self, forKey: .conversationID),
            kind: kind,
            title: try container.decode(String.self, forKey: .title),
            titleKind: titleKind,
            detail: try container.decode(String.self, forKey: .detail),
            icon: icon,
            time: time,
            approvalID: try container.decodeIfPresent(String.self, forKey: .approvalID),
            state: state,
            approvalSummary: approvalSummary
        )
        engineTitleKind = try container.decodeIfPresent(ConversationTitleKind.self, forKey: .engineTitleKind)
        errorCode = try container.decodeIfPresent(RunErrorCode.self, forKey: .errorCode)
        errorDetail = try container.decodeIfPresent(RunErrorDetail.self, forKey: .errorDetail)
        let rawActions = try container.decodeIfPresent([String].self, forKey: .actions) ?? []
        actions = try rawActions.map { rawAction in
            guard let action = ActivityActionKind(rawValue: rawAction) else {
                throw ActivityMappingError.unknownAction(rawAction)
            }
            return action
        }
    }
}

/// The title a row shows, in the given locale.
///
/// A prompt title shows as it arrived; the engine's own fallbacks format
/// from the catalog, so a Turkish screen never shows the English text the
/// engine kept in `title` for older clients.
public func activityTitleText(for item: ActivityItem, locale: Locale) -> String {
    if item.titleKind != .restarted, let kind = item.engineTitleKind,
        let title = engineConversationTitle(kind: kind, locale: locale)
    {
        return title
    }
    switch item.titleKind {
    case .prompt:
        return item.title
    case .scheduled:
        return String(localized: LocalizedStringResource("Scheduled work", locale: locale, bundle: .module))
    case .chat:
        return String(localized: LocalizedStringResource("Chat", locale: locale, bundle: .module))
    case .restarted:
        return String(
            localized: LocalizedStringResource(
                "Max restarted before this finished", locale: locale, bundle: .module
            )
        )
    case .memoryTidy:
        return String(localized: LocalizedStringResource("Tidy up memory", locale: locale, bundle: .module))
    }
}

/// One action kind in words, in the given locale, e.g. "Searched the web".
public func activityActionText(for kind: ActivityActionKind, locale: Locale) -> String {
    func word(_ key: String.LocalizationValue) -> String {
        String(
            localized: LocalizedStringResource(key, table: activityActionsTable, locale: locale, bundle: .module)
        )
    }
    switch kind {
    case .browsedWeb: return word("Searched the web")
    case .usedMac: return word("Used your Mac")
    case .readGoals: return word("Looked at your goals")
    case .updatedGoals: return word("Updated your goals")
    case .updatedMemory: return word("Updated its memory")
    case .replied: return word("Replied")
    }
}

/// What the row says Max did: its action kinds in words, joined for reading.
///
/// A row with no actions keeps its own title: a failed run, a waiting
/// approval, a restart, or an older maxd that sends no `actions` key.
public func activityActionTitleText(for item: ActivityItem, locale: Locale) -> String {
    guard !item.actions.isEmpty else {
        return activityTitleText(for: item, locale: locale)
    }
    return item.actions.map { activityActionText(for: $0, locale: locale) }.joined(separator: ", ")
}

/// The chat's own title, shown as the row's second line under the action
/// words; nil when the row has no actions, because then the title is the title.
public func activitySecondaryText(for item: ActivityItem, locale: Locale) -> String? {
    guard !item.actions.isEmpty else { return nil }
    let title = activityTitleText(for: item, locale: locale)
    return title.isEmpty ? nil : title
}

/// The detail a row shows, in the given locale.
///
/// A waiting row formats the localized prefix around the raw approval
/// summary. Failed rows localize known run codes; a restarted row keeps
/// the original owner prompt or localizes the engine-owned label instead.
public func activityDetailText(for item: ActivityItem, locale: Locale) -> String {
    if item.state == .waiting, let summary = item.approvalSummary {
        return String(
            localized: LocalizedStringResource(
                "Waiting for your approval: \(summary)", locale: locale, bundle: .module
            )
        )
    }
    if item.titleKind == .restarted {
        if let kind = item.engineTitleKind,
            let title = engineConversationTitle(kind: kind, locale: locale)
        {
            return title
        }
        return item.detail
    }
    if item.state == .failed || item.state == .interrupted {
        let code = item.errorCode ?? (item.state == .interrupted ? .interrupted : .unavailable)
        return runErrorText(
            for: MessageFailureOut(code: code, message: item.detail, errorDetail: item.errorDetail),
            locale: locale
        )
    }
    return item.detail
}
