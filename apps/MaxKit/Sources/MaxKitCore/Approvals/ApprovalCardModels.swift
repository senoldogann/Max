import Foundation

/// The glyphs an approval card may carry, mirroring the engine's
/// `ApprovalIcon`. An unknown kind from a newer engine decodes as
/// `.unknown` instead of failing the whole approval, and reads as the
/// generic glyph.
public enum ApprovalIcon: OpenEnum {
    case browser
    case desktop
    case mail
    case github
    case memory
    case goal
    case settings
    case generic
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "browser": self = .browser
        case "desktop": self = .desktop
        case "mail": self = .mail
        case "github": self = .github
        case "memory": self = .memory
        case "goal": self = .goal
        case "settings": self = .settings
        case "generic": self = .generic
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .browser: return "browser"
        case .desktop: return "desktop"
        case .mail: return "mail"
        case .github: return "github"
        case .memory: return "memory"
        case .goal: return "goal"
        case .settings: return "settings"
        case .generic: return "generic"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// The card-title kinds, mirroring the engine's `ApprovalTitleKey`.
/// The engine sends the kind plus typed arguments and the card words
/// the question through the catalog, so the headline is in the owner's
/// language. An unknown kind from a newer engine decodes as `.unknown`
/// instead of failing the whole approval, and reads as the generic title.
public enum ApprovalTitleKey: OpenEnum {
    case browserOpenSite
    case browserReadSite
    case browserUseControl
    case browserSubmitForm
    case desktopReadApp
    case desktopControlApp
    case settingsChange
    case memoryAppend
    case memoryEdit
    case goalRead
    case goalUpdate
    case generic
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "browser_open_site": self = .browserOpenSite
        case "browser_read_site": self = .browserReadSite
        case "browser_use_control": self = .browserUseControl
        case "browser_submit_form": self = .browserSubmitForm
        case "desktop_read_app": self = .desktopReadApp
        case "desktop_control_app": self = .desktopControlApp
        case "settings_change": self = .settingsChange
        case "memory_append": self = .memoryAppend
        case "memory_edit": self = .memoryEdit
        case "goal_read": self = .goalRead
        case "goal_update": self = .goalUpdate
        case "generic": self = .generic
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .browserOpenSite: return "browser_open_site"
        case .browserReadSite: return "browser_read_site"
        case .browserUseControl: return "browser_use_control"
        case .browserSubmitForm: return "browser_submit_form"
        case .desktopReadApp: return "desktop_read_app"
        case .desktopControlApp: return "desktop_control_app"
        case .settingsChange: return "settings_change"
        case .memoryAppend: return "memory_append"
        case .memoryEdit: return "memory_edit"
        case .goalRead: return "goal_read"
        case .goalUpdate: return "goal_update"
        case .generic: return "generic"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// The typed values a card title may name: a site, an app, the resolved
/// control, a goal or a memory file. Values only, never a sentence; empty
/// means the title does not name it.
public struct ApprovalTitleArgs: Codable, Equatable, Sendable {
    public var site: String
    public var app: String
    public var control: String
    public var goal: String
    public var file: String

    public init(
        site: String = "",
        app: String = "",
        control: String = "",
        goal: String = "",
        file: String = ""
    ) {
        self.site = site
        self.app = app
        self.control = control
        self.goal = goal
        self.file = file
    }

    enum CodingKeys: String, CodingKey {
        case site
        case app
        case control
        case goal
        case file
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        site = try container.decodeIfPresent(String.self, forKey: .site) ?? ""
        app = try container.decodeIfPresent(String.self, forKey: .app) ?? ""
        control = try container.decodeIfPresent(String.self, forKey: .control) ?? ""
        goal = try container.decodeIfPresent(String.self, forKey: .goal) ?? ""
        file = try container.decodeIfPresent(String.self, forKey: .file) ?? ""
    }
}

/// One key/value row of the approval card, built by the engine from the
/// resolved target. A sensitive row's value arrives already masked and is
/// masked again before it renders.
public struct ApprovalDetail: Codable, Equatable, Sendable {
    public var label: String
    public var value: String
    public var sensitive: Bool
    /// What the row carries: "command" rows chunk a shell command.
    /// Notifications read this explicit engine field, never the
    /// English label (review-424-r3). Nil from an older engine.
    public var kind: String?

    public init(
        label: String, value: String, sensitive: Bool = false, kind: String? = nil
    ) {
        self.label = label
        self.value = value
        self.sensitive = sensitive
        self.kind = kind
    }

    enum CodingKeys: String, CodingKey {
        case label
        case value
        case sensitive
        case kind
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        label = try container.decode(String.self, forKey: .label)
        value = try container.decode(String.self, forKey: .value)
        sensitive = try container.decodeIfPresent(Bool.self, forKey: .sensitive) ?? false
        kind = try container.decodeIfPresent(String.self, forKey: .kind)
    }
}

/// An approval the engine asked for, with its card presentation. The title
/// kind, icon and details are nil or empty from an older engine, which
/// reads as the generic title.
public struct ApprovalRequestedEvent: Equatable, Sendable {
    public var id: String
    /// The most specific category, as older engines sent it alone.
    public var category: ApprovalCategory
    /// Every category the approval covers, in the engine's catalog order.
    /// Never empty: an older engine that sent no array reads as
    /// `[category]`, so the card never shows fewer categories than today.
    public var categories: [ApprovalCategory]
    public var summary: String
    public var titleKey: ApprovalTitleKey?
    public var titleArgs: ApprovalTitleArgs
    public var icon: ApprovalIcon?
    public var details: [ApprovalDetail]
    /// Whether the card offers "Allow for this run" (task 392); false
    /// from an older engine, which never offers it.
    public var scopeOffered: Bool
    /// The "Always allow this site" offer (task 246): the exact
    /// `scheme://host` a rule would name. Nil from an older engine or
    /// when the card carries no offer.
    public var alwaysAllowSite: String?

    public init(
        id: String,
        category: ApprovalCategory,
        categories: [ApprovalCategory],
        summary: String,
        titleKey: ApprovalTitleKey? = nil,
        titleArgs: ApprovalTitleArgs = ApprovalTitleArgs(),
        icon: ApprovalIcon? = nil,
        details: [ApprovalDetail] = [],
        scopeOffered: Bool = false,
        alwaysAllowSite: String? = nil
    ) {
        self.id = id
        self.category = category
        self.categories = categories.isEmpty ? [category] : categories
        self.summary = summary
        self.titleKey = titleKey
        self.titleArgs = titleArgs
        self.icon = icon
        self.details = details
        self.scopeOffered = scopeOffered
        self.alwaysAllowSite = alwaysAllowSite
    }
}

/// One approval, as returned by the approval routes.
public struct Approval: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var runID: String
    public var tool: String
    /// The most specific category, as older engines sent it alone.
    public var category: ApprovalCategory
    /// Every category the approval covers, in the engine's catalog order.
    /// Never empty: an older engine that sent no array reads as
    /// `[category]`, so a row never shows fewer categories than today.
    public var categories: [ApprovalCategory]
    public var summary: String
    public var status: ApprovalStatus
    public var createdAt: String
    public var decidedAt: String?
    public var decidedByDevice: Int?
    /// How the decision was made (task 215): "device_proof" when the
    /// deciding device signed it, "bearer" when its token alone did.
    /// Nil from an older engine, or on a row decided before it was
    /// recorded.
    public var decidedCredentialKind: String?
    /// The run's conversation and its display title, and the schedule when
    /// the run came from one, so the lists can say which chat or scheduled
    /// job an approval belongs to. Nil from an older engine.
    public var conversationID: String?
    public var conversationTitle: String?
    public var scheduleID: String?
    /// The card presentation: a closed title kind plus typed arguments, a
    /// closed icon kind and the detail rows. Nil from an older engine,
    /// which sent only the summary and reads as the generic title.
    public var titleKey: ApprovalTitleKey?
    public var titleArgs: ApprovalTitleArgs?
    public var icon: ApprovalIcon?
    public var details: [ApprovalDetail]?
    /// Whether the card offers "Allow for this run" (task 392); false
    /// from an older engine, which never offers it.
    public var scopeOffered: Bool
    /// The "Always allow this site" offer, as on ApprovalRequestedEvent.
    public var alwaysAllowSite: String?

    public init(
        id: String,
        runID: String,
        tool: String,
        category: ApprovalCategory,
        categories: [ApprovalCategory],
        summary: String,
        status: ApprovalStatus,
        createdAt: String,
        decidedAt: String?,
        decidedByDevice: Int?,
        decidedCredentialKind: String? = nil,
        conversationID: String? = nil,
        conversationTitle: String? = nil,
        scheduleID: String? = nil,
        titleKey: ApprovalTitleKey? = nil,
        titleArgs: ApprovalTitleArgs? = nil,
        icon: ApprovalIcon? = nil,
        details: [ApprovalDetail]? = nil,
        scopeOffered: Bool = false,
        alwaysAllowSite: String? = nil
    ) {
        self.id = id
        self.runID = runID
        self.tool = tool
        self.category = category
        self.categories = categories.isEmpty ? [category] : categories
        self.summary = summary
        self.status = status
        self.createdAt = createdAt
        self.decidedAt = decidedAt
        self.decidedByDevice = decidedByDevice
        self.decidedCredentialKind = decidedCredentialKind
        self.conversationID = conversationID
        self.conversationTitle = conversationTitle
        self.scheduleID = scheduleID
        self.titleKey = titleKey
        self.titleArgs = titleArgs
        self.icon = icon
        self.details = details
        self.scopeOffered = scopeOffered
        self.alwaysAllowSite = alwaysAllowSite
    }

    enum CodingKeys: String, CodingKey {
        case id
        case runID = "run_id"
        case tool
        case category
        case categories
        case summary
        case status
        case createdAt = "created_at"
        case decidedAt = "decided_at"
        case decidedByDevice = "decided_by_device"
        case decidedCredentialKind = "decided_credential_kind"
        case conversationID = "conversation_id"
        case conversationTitle = "conversation_title"
        case scheduleID = "schedule_id"
        case titleKey = "title_key"
        case titleArgs = "title_args"
        case icon
        case details
        case scopeOffered = "scope_offered"
        case alwaysAllowSite = "always_allow_site"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        runID = try container.decode(String.self, forKey: .runID)
        tool = try container.decode(String.self, forKey: .tool)
        category = try container.decode(ApprovalCategory.self, forKey: .category)
        // An older engine sent no array, and an empty one covers nothing:
        // both read as the single category, never fewer than today. An
        // unknown value in the array decodes as `.unknown`, like the
        // single category, instead of dropping the whole list.
        let decoded = try container.decodeIfPresent(
            [ApprovalCategory].self, forKey: .categories
        )
        categories = decoded.flatMap { $0.isEmpty ? nil : $0 } ?? [category]
        summary = try container.decode(String.self, forKey: .summary)
        status = try container.decode(ApprovalStatus.self, forKey: .status)
        createdAt = try container.decode(String.self, forKey: .createdAt)
        decidedAt = try container.decodeIfPresent(String.self, forKey: .decidedAt)
        decidedByDevice = try container.decodeIfPresent(Int.self, forKey: .decidedByDevice)
        decidedCredentialKind = try container.decodeIfPresent(
            String.self, forKey: .decidedCredentialKind
        )
        conversationID = try container.decodeIfPresent(String.self, forKey: .conversationID)
        conversationTitle = try container.decodeIfPresent(
            String.self, forKey: .conversationTitle
        )
        scheduleID = try container.decodeIfPresent(String.self, forKey: .scheduleID)
        titleKey = try container.decodeIfPresent(ApprovalTitleKey.self, forKey: .titleKey)
        titleArgs = try container.decodeIfPresent(ApprovalTitleArgs.self, forKey: .titleArgs)
        icon = try container.decodeIfPresent(ApprovalIcon.self, forKey: .icon)
        details = try container.decodeIfPresent([ApprovalDetail].self, forKey: .details)
        scopeOffered = try container.decodeIfPresent(Bool.self, forKey: .scopeOffered) ?? false
        alwaysAllowSite = try container.decodeIfPresent(String.self, forKey: .alwaysAllowSite)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(id, forKey: .id)
        try container.encode(runID, forKey: .runID)
        try container.encode(tool, forKey: .tool)
        try container.encode(category, forKey: .category)
        try container.encode(categories, forKey: .categories)
        try container.encode(summary, forKey: .summary)
        try container.encode(status, forKey: .status)
        try container.encode(createdAt, forKey: .createdAt)
        try container.encodeIfPresent(decidedAt, forKey: .decidedAt)
        try container.encodeIfPresent(decidedByDevice, forKey: .decidedByDevice)
        try container.encodeIfPresent(decidedCredentialKind, forKey: .decidedCredentialKind)
        try container.encodeIfPresent(conversationID, forKey: .conversationID)
        try container.encodeIfPresent(conversationTitle, forKey: .conversationTitle)
        try container.encodeIfPresent(scheduleID, forKey: .scheduleID)
        try container.encodeIfPresent(titleKey, forKey: .titleKey)
        try container.encodeIfPresent(titleArgs, forKey: .titleArgs)
        try container.encodeIfPresent(icon, forKey: .icon)
        try container.encodeIfPresent(details, forKey: .details)
        try container.encode(scopeOffered, forKey: .scopeOffered)
        try container.encodeIfPresent(alwaysAllowSite, forKey: .alwaysAllowSite)
    }
}

