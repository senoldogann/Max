import Foundation

/// Why an activity row could not be read.
public enum ActivityMappingError: Error, Equatable {
    case missingApprovalSummary(String)
    case invalidDate(String)
}

extension ActivityMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .missingApprovalSummary(let id):
            return String(
                localized: "the activity feed returned a waiting row without its approval summary: \(id)", table: "ActivityActions",
                bundle: .module
            )
        case .invalidDate(let time):
            return String(localized: "the activity feed returned an invalid time: \(time)", table: "ActivityActions", bundle: .module)
        }
    }
}

/// One activity timeline row: what Max did in one finished run.
///
/// Mirrors the engine's `ActivityItemOut` exactly. The wire names are snake case,
/// and a kind, icon, state, title kind or action this app does not know
/// decodes as `.unknown` instead of failing the whole list. `approvalID`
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
/// `refusal` is the last step refused before any card in the run
/// (task 387), so a run the app did not watch still says why a step
/// did not happen; nil when nothing was refused, and from an older
/// maxd that sends no key at all.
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
    public var refusal: StepRefusal? = nil
    /// The run was cut off and may be resumed (task 333); false from an
    /// older engine, which sends no such key.
    public var canResume: Bool = false
    /// The stored outcome line and narrative (task 539); nil from an
    /// older maxd and for a run still in flight.
    public var outcome: String? = nil
    public var narrative: String? = nil
    /// What `outcome` is when the engine wrote it itself (task 684):
    /// the ideas run's fixed reply, so the row words its second line
    /// from the catalog instead of showing the stored English. Nil
    /// for model text and from an older maxd that sends no key.
    public var outcomeKind: EngineMessageKind? = nil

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
        case refusal
        case canResume = "can_resume"
        case outcome
        case narrative
        case outcomeKind = "outcome_kind"
    }
}

extension ActivityItem: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let kind = try container.decode(ActivityKind.self, forKey: .kind)
        let icon = try container.decode(ActivityIcon.self, forKey: .icon)
        let state = try container.decode(ActivityState.self, forKey: .state)
        let titleKind = try container.decode(ActivityTitleKind.self, forKey: .titleKind)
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
        actions = rawActions.map(ActivityActionKind.init(rawValue:))
        conversationTitle = try container.decodeIfPresent(String.self, forKey: .conversationTitle)
        isMainChat = try container.decodeIfPresent(Bool.self, forKey: .isMainChat) ?? false
        refusal = try container.decodeIfPresent(StepRefusal.self, forKey: .refusal)
        canResume = try container.decodeIfPresent(Bool.self, forKey: .canResume) ?? false
        outcome = try container.decodeIfPresent(String.self, forKey: .outcome)
        narrative = try container.decodeIfPresent(String.self, forKey: .narrative)
        outcomeKind = try container.decodeIfPresent(EngineMessageKind.self, forKey: .outcomeKind)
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
            ?? String(localized: LocalizedStringResource("Chat", table: "Shared", locale: locale, bundle: .module))
    case .chat:
        if !item.isMainChat, let title = sideChatTitle(for: item) { return title }
        return String(localized: LocalizedStringResource("Chat", table: "Shared", locale: locale, bundle: .module))
    case .scheduled:
        return String(localized: LocalizedStringResource("Scheduled work", table: "Shared", locale: locale, bundle: .module))
    case .restarted:
        return String(
            localized: LocalizedStringResource(
                "Max restarted before this finished", table: "ActivityActions", locale: locale, bundle: .module
            )
        )
    case .memoryTidy:
        return String(localized: LocalizedStringResource("Tidy up memory", table: "Shared", locale: locale, bundle: .module))
    case .unknown:
        return markdownPreview(item.title)
    }
}

/// The first line of what was asked, whitespace collapsed, at most 60
/// characters with an ellipsis. Empty when the message has no text, for
/// example an attachment-only message.
public func activityPromptTitle(_ prompt: String) -> String {
    let firstLine = prompt.split(separator: "\n", omittingEmptySubsequences: false)
        .first { !$0.trimmingCharacters(in: .whitespaces).isEmpty } ?? ""
    let flat = markdownPreview(String(firstLine))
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
    func word(_ key: String.LocalizationValue, table: String = activityActionsTable) -> String {
        String(
            localized: LocalizedStringResource(key, table: table, locale: locale, bundle: .module)
        )
    }
    switch kind {
    case .browsedWeb: return word("Searched the web")
    case .usedMac: return word("Used your Mac")
    case .readGoals: return word("Looked at your goals")
    case .updatedGoals: return word("Updated your goals")
    case .readMemory: return word("Looked at past chats")
    case .updatedMemory: return word("Updated its memory")
    case .startedSubagent: return word("Started a helper")
    case .replied: return word("Replied")
    case .unknown: return word("Unknown", table: "Shared")
    }
}

/// What the row says Max did: its action kinds in words, joined for reading.
public func activityActionsText(for item: ActivityItem, locale: Locale) -> String {
    item.actions.map { activityActionText(for: $0, locale: locale) }.joined(separator: ", ")
}

/// The outcome line a row or the run sheet shows, in the given locale.
///
/// An outcome the engine wrote itself (`outcomeKind`, task 684) words
/// from the catalog, the same copy the chat bubble and the chat-list
/// preview use, so a Turkish screen never reads the stored English
/// under a Turkish title. An unknown kind has no words of its own, so
/// the stored line reads instead, and model text stays as recorded.
public func activityOutcomeText(for item: ActivityItem, locale: Locale) -> String? {
    guard let outcome = item.outcome else { return nil }
    let kindText = (item.outcomeKind?.text(locale: locale)).flatMap { $0.isEmpty ? nil : $0 }
    return kindText ?? outcome
}

/// The narrative the run sheet shows, in the given locale. The ideas
/// run's narrative is its fixed reply whole, the same sentence as its
/// outcome, so it localizes with it; any other narrative is the
/// model's own paragraph and stays as recorded.
public func activityNarrativeText(for item: ActivityItem, locale: Locale) -> String? {
    guard let narrative = item.narrative else { return nil }
    guard narrative == item.outcome else { return narrative }
    return activityOutcomeText(for: item, locale: locale) ?? narrative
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
    // The stored outcome line is the row's second line (task 539);
    // the action kinds are the fallback for older runs.
    if item.state == .finished, let outcome = activityOutcomeText(for: item, locale: locale).map(markdownPreview),
        !outcome.isEmpty
    {
        return outcome
    }
    var parts: [String] = []
    if item.state == .running {
        parts.append(
            String(localized: LocalizedStringResource("Running", table: "ActivityActions", locale: locale, bundle: .module))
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
        return String(localized: LocalizedStringResource("Scheduled work", table: "Shared", locale: locale, bundle: .module))
    case .chat, .failed, .interrupted:
        guard !item.isMainChat, item.titleKind == .prompt, let title = sideChatTitle(for: item) else {
            return nil
        }
        return title
    case .unknown:
        return nil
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
                "Waiting for your approval: \(summary)", table: "ActivityActions", locale: locale, bundle: .module
            )
        )
    }
    if item.state == .running {
        return String(localized: LocalizedStringResource("Running", table: "ActivityActions", locale: locale, bundle: .module))
    }
    if item.titleKind == .restarted {
        if let kind = item.engineTitleKind,
            let title = engineConversationTitle(kind: kind, locale: locale)
        {
            return title
        }
        return markdownPreview(item.detail)
    }
    if item.state == .failed || item.state == .interrupted {
        let code = item.errorCode ?? (item.state == .interrupted ? .interrupted : .unavailable)
        return runErrorText(
            for: MessageFailureOut(code: code, message: item.detail, errorDetail: item.errorDetail),
            locale: locale
        )
    }
    return markdownPreview(item.detail)
}

/// The refused step's line on the row, in the given locale: the same
/// words the chat row shows, as one line under what Max did, so a
/// scheduled or goal run the app did not watch still says why a step
/// did not happen. Nil when nothing in the run was refused. The
/// activity wire carries no categories, so a policy block's line
/// names no category here.
public func activityRefusalText(for item: ActivityItem, locale: Locale) -> String? {
    item.refusal.map {
        stepRefusalLineText(
            $0, actionKind: item.actions.first { $0 != .replied }, locale: locale)
    }
}
