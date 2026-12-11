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

/// What state a row is in: waiting for the owner's decision, running
/// while the run is still in flight, or the run's outcome once it ends.
/// Mirrors the engine's `ActivityState`.
public enum ActivityState: String, Codable, CaseIterable, Sendable {
    case waiting
    case running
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
/// the same kind, and a running row from either; a running row carries an
/// `approvalID` while it waits on an approval, and no `approvalSummary`.
/// `approvalSummary` carries the raw approval summary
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
    /// What Max did, in words' worth of kinds: the row's second line.
    /// Empty for a waiting, failed or interrupted row, for a running row
    /// that has not used a tool yet, and for an older maxd that sends no
    /// `actions` key at all.
    public var actions: [ActivityActionKind] = []
    public var conversationTitle: String? = nil
    public var isMainChat: Bool = false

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
        case conversationTitle = "conversation_title"
        case isMainChat = "is_main_chat"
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
        conversationTitle = try container.decodeIfPresent(String.self, forKey: .conversationTitle)
        isMainChat = try container.decodeIfPresent(Bool.self, forKey: .isMainChat) ?? false
    }
}

/// The title a row shows, in the given locale: what was asked.
///
/// A prompt title is the first line of the owner's message that started
/// the run, trimmed to about 60 characters, so two runs in one chat read
/// differently instead of both saying "Chat". A run whose message has no
/// text falls back to its side chat's title, and the engine's own
/// fallbacks format from the catalog, so a Turkish screen never shows
/// the English text the engine kept in `title` for older clients.
public func activityTitleText(for item: ActivityItem, locale: Locale) -> String {
    if item.titleKind != .restarted, let kind = item.engineTitleKind,
        let title = engineConversationTitle(kind: kind, locale: locale)
    {
        return title
    }
    switch item.titleKind {
    case .prompt:
        let asked = activityPromptTitle(item.title)
        if !asked.isEmpty { return asked }
        return sideChatTitle(for: item)
            ?? String(localized: LocalizedStringResource("Chat", locale: locale, bundle: .module))
    case .chat:
        if !item.isMainChat, let title = sideChatTitle(for: item) { return title }
        return String(localized: LocalizedStringResource("Chat", locale: locale, bundle: .module))
    case .scheduled:
        return String(localized: LocalizedStringResource("Scheduled work", locale: locale, bundle: .module))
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

/// The first line of what was asked, whitespace collapsed, at most 60
/// characters with an ellipsis. Empty when the message has no text, for
/// example an attachment-only message.
public func activityPromptTitle(_ prompt: String) -> String {
    let firstLine = prompt.split(separator: "\n", omittingEmptySubsequences: false)
        .first { !$0.trimmingCharacters(in: .whitespaces).isEmpty } ?? ""
    let flat = firstLine.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    guard flat.count > 60 else { return flat }
    return String(flat.prefix(59)).trimmingCharacters(in: .whitespaces) + "…"
}

/// The side chat's own title, trimmed; nil for the main chat, an untitled
/// chat, or an older maxd that sends no title.
private func sideChatTitle(for item: ActivityItem) -> String? {
    guard let title = item.conversationTitle?.trimmingCharacters(in: .whitespacesAndNewlines),
        !title.isEmpty
    else { return nil }
    return title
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
public func activityActionsText(for item: ActivityItem, locale: Locale) -> String {
    item.actions.map { activityActionText(for: $0, locale: locale) }.joined(separator: ", ")
}

/// The row's second line under what was asked: which side chat or
/// schedule the run came from, then what Max did in words. Nil when the
/// row has no actions and is not running, because then the detail (the
/// error, the approval) is the second line.
///
/// A running row always says so first: with no tool used yet it reads
/// just "Running", and with tools it reads "Running · Searched the web".
/// Only what tells rows apart is kept: the owner has one main chat, so it
/// is never named, and "Replied" is true of every run, so it shows only
/// beside another action. A main-chat run that only replied has an empty
/// second line, never the engine's raw tool list.
public func activitySecondaryText(for item: ActivityItem, locale: Locale) -> String? {
    var parts: [String] = []
    if item.state == .running {
        parts.append(
            String(localized: LocalizedStringResource("Running", locale: locale, bundle: .module))
        )
    }
    guard !item.actions.isEmpty || item.state == .running else { return nil }
    if let origin = activityOriginText(for: item, locale: locale) { parts.append(origin) }
    let telling = item.actions.filter { $0 != .replied }
    if !telling.isEmpty {
        parts.append(telling.map { activityActionText(for: $0, locale: locale) }.joined(separator: ", "))
    }
    return parts.joined(separator: " · ")
}

/// Which chat a run came from, in the given locale: the side chat's title,
/// or scheduled work. Nil for the main chat, when the title already says
/// it, or when an older maxd sends no title.
private func activityOriginText(for item: ActivityItem, locale: Locale) -> String? {
    switch item.kind {
    case .scheduled:
        guard item.titleKind == .prompt else { return nil }
        return String(localized: LocalizedStringResource("Scheduled work", locale: locale, bundle: .module))
    case .chat, .failed, .interrupted:
        guard !item.isMainChat, item.titleKind == .prompt, let title = sideChatTitle(for: item) else {
            return nil
        }
        return title
    }
}

/// The detail a row shows, in the given locale.
///
/// A waiting row formats the localized prefix around the raw approval
/// summary. A running row says it is running, never the engine's raw
/// tool list in `detail`. Failed rows localize known run codes; a
/// restarted row keeps the original owner prompt or localizes the
/// engine-owned label instead.
public func activityDetailText(for item: ActivityItem, locale: Locale) -> String {
    if item.state == .waiting, let summary = item.approvalSummary {
        return String(
            localized: LocalizedStringResource(
                "Waiting for your approval: \(summary)", locale: locale, bundle: .module
            )
        )
    }
    if item.state == .running {
        return String(localized: LocalizedStringResource("Running", locale: locale, bundle: .module))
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
