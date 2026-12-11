import Foundation

/// The closed set of glyphs an approval card may carry, mirroring the
/// engine's `ApprovalIcon`. An unknown kind from a newer engine decodes as
/// generic instead of failing the whole approval.
public enum ApprovalIcon: String, Equatable, Sendable {
    case browser
    case desktop
    case mail
    case github
    case memory
    case goal
    case settings
    case generic
}

extension ApprovalIcon: Codable {
    public init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = ApprovalIcon(rawValue: raw) ?? .generic
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

/// The closed set of card-title kinds, mirroring the engine's
/// `ApprovalTitleKey`. The engine sends the kind plus typed arguments and
/// the card words the question through the catalog, so the headline is in
/// the owner's language. An unknown kind from a newer engine decodes as
/// generic instead of failing the whole approval.
public enum ApprovalTitleKey: String, Equatable, Sendable {
    case browserOpenSite = "browser_open_site"
    case browserReadSite = "browser_read_site"
    case browserUseControl = "browser_use_control"
    case browserSubmitForm = "browser_submit_form"
    case desktopReadApp = "desktop_read_app"
    case desktopControlApp = "desktop_control_app"
    case settingsChange = "settings_change"
    case memoryAppend = "memory_append"
    case memoryEdit = "memory_edit"
    case goalRead = "goal_read"
    case goalUpdate = "goal_update"
    case generic
}

extension ApprovalTitleKey: Codable {
    public init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = ApprovalTitleKey(rawValue: raw) ?? .generic
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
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

    public init(label: String, value: String, sensitive: Bool = false) {
        self.label = label
        self.value = value
        self.sensitive = sensitive
    }

    enum CodingKeys: String, CodingKey {
        case label
        case value
        case sensitive
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        label = try container.decode(String.self, forKey: .label)
        value = try container.decode(String.self, forKey: .value)
        sensitive = try container.decodeIfPresent(Bool.self, forKey: .sensitive) ?? false
    }
}

/// An approval the engine asked for, with its card presentation. The title
/// kind, icon and details are nil or empty from an older engine, which
/// reads as the generic title.
public struct ApprovalRequestedEvent: Equatable, Sendable {
    public var id: String
    public var category: ApprovalCategory
    public var summary: String
    public var titleKey: ApprovalTitleKey?
    public var titleArgs: ApprovalTitleArgs
    public var icon: ApprovalIcon?
    public var details: [ApprovalDetail]

    public init(
        id: String,
        category: ApprovalCategory,
        summary: String,
        titleKey: ApprovalTitleKey? = nil,
        titleArgs: ApprovalTitleArgs = ApprovalTitleArgs(),
        icon: ApprovalIcon? = nil,
        details: [ApprovalDetail] = []
    ) {
        self.id = id
        self.category = category
        self.summary = summary
        self.titleKey = titleKey
        self.titleArgs = titleArgs
        self.icon = icon
        self.details = details
    }
}

/// One approval, as returned by the approval routes.
public struct Approval: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var runID: String
    public var tool: String
    public var category: ApprovalCategory
    public var summary: String
    public var status: ApprovalStatus
    public var createdAt: String
    public var decidedAt: String?
    public var decidedByDevice: Int?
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

    public init(
        id: String,
        runID: String,
        tool: String,
        category: ApprovalCategory,
        summary: String,
        status: ApprovalStatus,
        createdAt: String,
        decidedAt: String?,
        decidedByDevice: Int?,
        conversationID: String? = nil,
        conversationTitle: String? = nil,
        scheduleID: String? = nil,
        titleKey: ApprovalTitleKey? = nil,
        titleArgs: ApprovalTitleArgs? = nil,
        icon: ApprovalIcon? = nil,
        details: [ApprovalDetail]? = nil
    ) {
        self.id = id
        self.runID = runID
        self.tool = tool
        self.category = category
        self.summary = summary
        self.status = status
        self.createdAt = createdAt
        self.decidedAt = decidedAt
        self.decidedByDevice = decidedByDevice
        self.conversationID = conversationID
        self.conversationTitle = conversationTitle
        self.scheduleID = scheduleID
        self.titleKey = titleKey
        self.titleArgs = titleArgs
        self.icon = icon
        self.details = details
    }

    enum CodingKeys: String, CodingKey {
        case id
        case runID = "run_id"
        case tool
        case category
        case summary
        case status
        case createdAt = "created_at"
        case decidedAt = "decided_at"
        case decidedByDevice = "decided_by_device"
        case conversationID = "conversation_id"
        case conversationTitle = "conversation_title"
        case scheduleID = "schedule_id"
        case titleKey = "title_key"
        case titleArgs = "title_args"
        case icon
        case details
    }
}

