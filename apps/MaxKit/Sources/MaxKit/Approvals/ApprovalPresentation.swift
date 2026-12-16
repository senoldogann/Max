import Foundation

/// How one approval row draws itself: the status words, the status dot
/// beside them and the category glyph.
public struct ApprovalRowPresentation: Equatable, Sendable {
    public var statusText: String
    public var statusDot: MaxTheme.ColorToken
    public var icon: MaxIcon

    public init(statusText: String, statusDot: MaxTheme.ColorToken, icon: MaxIcon) {
        self.statusText = statusText
        self.statusDot = statusDot
        self.icon = icon
    }
}

/// The glyph of one risky-action category, shared by the chat card and the lists.
/// An unknown category has no glyph of its own, so it reads as neutral.
public func approvalCategoryIcon(_ category: ApprovalCategory) -> MaxIcon {
    switch category {
    case .webBrowsing: return .globe
    case .desktopControl: return .monitor
    case .memory: return .fileText
    case .payment: return .wallet
    case .send: return .send
    case .delete: return .fileText
    case .systemSettings: return .settings
    case .runCommands: return .laptop
    case .unknown: return .more
    }
}

/// The presentation of one approval row. A pending row is still the owner's
/// to decide, so it carries the amber waiting dot; history reads by its outcome.
/// The glyph is the connector or app kind the engine named, as on the chat
/// card; an older engine that sent no icon reads by category.
public func approvalRowPresentation(for approval: Approval) -> ApprovalRowPresentation {
    let statusText: String
    let statusDot: MaxTheme.ColorToken
    switch approval.status {
    case .pending:
        statusText = String(localized: "Pending", table: "Approvals", bundle: .module)
        statusDot = .statusAmber
    case .allowed:
        statusText = String(localized: "Allowed", table: "Shared", bundle: .module)
        statusDot = .statusGreen
    case .denied:
        statusText = String(localized: "Denied", table: "Shared", bundle: .module)
        statusDot = .destructive
    case .expired:
        statusText = String(localized: "Expired", table: "Shared", bundle: .module)
        statusDot = .textSecondary
    case .unknown:
        statusText = String(localized: "Unknown", table: "Shared", bundle: .module)
        statusDot = .textSecondary
    }
    return ApprovalRowPresentation(
        statusText: statusText,
        statusDot: statusDot,
        icon: approval.icon.map(approvalIconGlyph)
            ?? approvalCategoryIcon(approval.category)
    )
}

/// Where one approval acted, for the history rows: the site it touched, or
/// the app by its known name, from the title arguments or the Site/App
/// detail row. A target whose detail row is sensitive is never named;
/// nil when the engine named none, so no place is invented.
public func approvalTargetText(for approval: Approval) -> String? {
    let sensitive = Set((approval.details ?? []).filter(\.sensitive).map(\.label))
    if !sensitive.contains("Site"),
        let site = approval.titleArgs?.site, let text = oneLineText(site)
    {
        return text
    }
    if !sensitive.contains("App"),
        let app = approval.titleArgs?.app, let text = oneLineText(app)
    {
        return displayName(forBundleID: text)
    }
    for label in ["Site", "App"] where !sensitive.contains(label) {
        let detail = approval.details?.first { $0.label == label }
        if let detail, let text = oneLineText(detail.value) {
            return label == "App" ? appDetailName(text) : text
        }
    }
    return nil
}

/// The name in an App detail row: the engine writes "Name (bundle.id)",
/// so the name wins; "(bundle.id)" or a bare id reads by display name.
private func appDetailName(_ text: String) -> String {
    if let open = text.range(of: " (", options: .backwards) {
        let name = String(text[..<open.lowerBound])
        if !name.isEmpty { return name }
    }
    if text.hasPrefix("("), text.hasSuffix(")") {
        return displayName(forBundleID: String(text.dropFirst().dropLast()))
    }
    return displayName(forBundleID: text)
}

/// The headline of an approval in the lists: the same localized question
/// the chat card asks ("Max bu siteyi açsın mı?"), never the engine's own
/// summary. An older engine that sent no title key reads as the generic title.
public func approvalListTitle(for approval: Approval, locale: Locale) -> String {
    approvalTitleText(
        key: approval.titleKey,
        args: approval.titleArgs ?? ApprovalTitleArgs(),
        category: approval.category,
        locale: locale
    )
}

/// The caption under an approval in the lists: its status and when it was
/// asked or decided, "Allowed · Today 14:05". The time is left out when
/// maxd sent one that does not parse.
public func approvalStatusLine(
    for approval: Approval, now: Date, calendar: Calendar, locale: Locale
) -> String {
    let status = approvalRowPresentation(for: approval).statusText
    guard let date = approvalDisplayDate(approval) else { return status }
    return "\(status) · \(relativeTimeText(date, now: now, calendar: calendar, locale: locale))"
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
    guard let raw = conversation.approvalMode else { return nil }
    let mode = ApprovalMode(rawValue: raw)
    return mode.isUnknown ? nil : mode
}

/// The line under an approval's summary: which chat or scheduled job it
/// belongs to. A scheduled run reads with its schedule's prompt, a chat
/// with its title; one with neither reads with the localized fallback
/// for its kind.
public func approvalSourceText(for approval: Approval, locale: Locale) -> String {
    let title = approval.conversationTitle.flatMap(oneLineText)
        ?? fallbackApprovalSourceTitle(scheduled: approval.scheduleID != nil, locale: locale)
    if approval.scheduleID != nil {
        return String(
            localized: LocalizedStringResource("Scheduled: \(title)", table: "Approvals", locale: locale, bundle: .module)
        )
    }
    return String(
        localized: LocalizedStringResource("Chat: \(title)", table: "Approvals", locale: locale, bundle: .module)
    )
}

/// The title for an approval whose conversation sent none: a scheduled
/// run reads as scheduled work, a chat as a new chat.
private func fallbackApprovalSourceTitle(scheduled: Bool, locale: Locale) -> String {
    if scheduled {
        return String(
            localized: LocalizedStringResource("Scheduled work", table: "Shared", locale: locale, bundle: .module)
        )
    }
    return String(
        localized: LocalizedStringResource("New chat", table: "Shared", locale: locale, bundle: .module)
    )
}

/// The glyph of one approval icon kind, shared by the chat card and the lists.
public func approvalIconGlyph(_ icon: ApprovalIcon) -> MaxIcon {
    switch icon {
    case .browser: return .globe
    case .desktop: return .monitor
    case .mail: return .chat
    case .github: return .laptop
    case .memory: return .fileText
    case .goal: return .goals
    case .settings: return .settings
    case .calendar: return .calendar
    case .generic: return .shieldCheck
    case .unknown: return .shieldCheck
    }
}

/// One detail row as the card draws it: a localized label for the labels the
/// engine is known to send, a value the owner can read (a bundle id as its
/// app name, an action id as its words, never the raw id), and a mask in
/// place of a sensitive value so a raw secret can never render even if one
/// arrived.
public struct ApprovalDetailRow: Equatable, Sendable {
    public var label: String
    public var value: String

    public init(label: String, value: String) {
        self.label = label
        self.value = value
    }
}

/// Whether a notification for this title kind may offer Allow, or must
/// offer Open and Deny only (task 319 round 2). The notification body
/// is only the summary, so an approval whose card promises the whole
/// stored text -- a memory, goal or schedule write, the SOUL.md write
/// among them -- is opened and read on the card, never allowed from
/// the summary. The generic card and any kind this build does not know
/// (including a missing kind from an older engine) open too:
/// only the kinds whose summary names the whole action offer Allow.
/// The engine applies the same rule to the push category; both apps
/// apply it here, the Mac when posting, iOS when an Allow arrives.
public func approvalNotificationOffersAllow(_ titleKey: ApprovalTitleKey?) -> Bool {
    switch titleKey {
    case .browserOpenSite, .browserReadSite, .browserUseControl, .browserSubmitForm,
        .desktopReadApp, .desktopControlApp, .settingsChange, .goalRead:
        return true
    case .memoryAppend, .memoryEdit, .goalUpdate, .calendarCreateEvent, .calendarCreateReminder,
        .scheduleCreate, .scheduleDelete, .webFetchSend, .generic, .unknown, nil:
        return false
    }
}

/// Whether a pending-approval list row shows the approval's detail rows
/// in full before its Allow button (task 319 round 3). A notification's
/// Open lands on the approvals list, not the chat card, so for every
/// kind whose notification may not offer Allow -- the summary alone
/// does not name the whole action -- the list row itself must show
/// what the owner is allowing, uncut, exactly as the card does.
public func approvalListRowShowsDetails(_ titleKey: ApprovalTitleKey?) -> Bool {
    !approvalNotificationOffersAllow(titleKey)
}

/// Whether an Allow tapped on a notification may decide the approval,
/// from the title kind the notification carries (task 319 round 3).
/// The Mac re-checks this when the action arrives, as iOS does: a
/// notification an older app posted, with no title kind in it, opens
/// the app instead of allowing from the summary alone.
public func approvalNotificationAllowPermitted(titleKeyRawValue: String?) -> Bool {
    approvalNotificationOffersAllow(titleKeyRawValue.map { ApprovalTitleKey(rawValue: $0) })
}

/// The value the card shows for one detail row: a mask for a sensitive
/// value, words for an action id, and any other value verbatim. The App
/// row keeps the exact bundle id: a name guessed from it can be wrong, so
/// only the title uses the guess and this row stays the real identity.
func approvalDetailValue(_ detail: ApprovalDetail, locale: Locale) -> String {
    if detail.sensitive {
        return "••••••••"
    }
    if detail.kind != "detail" && detail.kind != "command" && detail.kind != nil
        && detail.value.count > 280
    {
        // An unknown kind's long value previews cut (task 361) and its
        // Allow never opens: the app cannot show it whole.
        return approvalFullTextPreview(detail.value)
    }
    switch detail.label {
    case "Action": return approvalActionLabel(detail.value, locale: locale)
    case "Risky actions": return approvalModeLabel(detail.value, locale: locale)
    case "When": return approvalScheduleWhenText(detail.value, locale: locale)
    default: return detail.value
    }
}

/// A schedule card's mode row: the mode id in the words the schedule menu uses.
private func approvalModeLabel(_ value: String, locale: Locale) -> String {
    let key: String.LocalizationValue
    switch value {
    case "ask_risky": key = "Ask before risky actions"
    case "full_auto": key = "Run without asking"
    default: return value
    }
    return String(localized: LocalizedStringResource(key, table: "Schedules", locale: locale, bundle: .module))
}

public func approvalDetailLabelText(_ label: String, locale: Locale) -> String {
    let key: String.LocalizationValue?
    switch label {
    case "Site": key = "Site"
    case "App": key = "App"
    case "Action": key = "Action"
    case "Button": key = "Button"
    case "Control": key = "Control"
    case "Form fields": key = "Form fields"
    case "Key": key = "Key"
    case "Typed text": key = "Typed text"
    case "File": key = "File"
    case "Goal": key = "Goal"
    case "Title": key = "Title"
    case "Prompt": key = "Prompt"
    case "Progress note": key = "Progress note"
    case "When": key = "When"
    case "List": key = "List"
    case "Timezone": key = "Timezone"
    case "Goal category": key = "Goal category"
    case "Status": key = "Status"
    case "Schedule": key = "Schedule"
    case "Needs desktop": key = "Needs desktop"
    case "Risky actions":
        return String(localized: LocalizedStringResource("Risky actions", table: "Schedules", locale: locale, bundle: .module))
    case "Category":
        return String(localized: LocalizedStringResource("Category", table: "Shared", locale: locale, bundle: .module))
    case "Calendar":
        // The Permissions table already owns this word (one key, one table per bundle).
        return String(localized: LocalizedStringResource("Calendar", table: "Permissions", locale: locale, bundle: .module))
    case "Location":
        // The Privacy table already owns this word (one key, one table per bundle).
        return String(localized: LocalizedStringResource("Location", table: "Privacy", locale: locale, bundle: .module))
    default: key = nil
    }
    guard let key else { return label }
    return String(localized: LocalizedStringResource(key, table: "Approvals", locale: locale, bundle: .module))
}

/// The categories of one approval as one caption line for the lists, in
/// the engine's catalog order: every category the approval covers, never
/// only the most specific one.
public func approvalCategoryLine(
    _ categories: [ApprovalCategory], locale: Locale
) -> String {
    categories.map { $0.label(locale: locale) }.joined(separator: " · ")
}

/// The detail rows the approval card draws: one Category row per category
/// the approval covers, with the engine's detail rows around them.
///
/// The engine's own single Category detail row is replaced by the full
/// set at its position, so no category is shown twice and none is
/// dropped; with no detail rows, or none of them a Category row, the
/// category rows stand first. An older engine that sent one category
/// reads exactly as before.
public func approvalCardRows(
    categories: [ApprovalCategory],
    details: [ApprovalDetail],
    fullText: [ApprovalFullTextRow] = [],
    locale: Locale
) -> [ApprovalDetailRow] {
    let categoryRows = categories.map { category in
        ApprovalDetailRow(
            label: String(
                localized: LocalizedStringResource("Category", table: "Shared", locale: locale, bundle: .module)
            ),
            value: category.label(locale: locale)
        )
    }
    var rows: [ApprovalDetailRow] = []
    var placedCategories = false
    var unmatched = fullText
    for detail in details {
        if detail.label == "Category" {
            if !placedCategories {
                rows.append(contentsOf: categoryRows)
                placedCategories = true
            }
        } else {
            let match = unmatched.firstIndex(where: { $0.label == detail.label })
                .map { [unmatched.remove(at: $0)] } ?? []
            rows.append(
                contentsOf: approvalDetailRows([detail], fullText: match, locale: locale)
            )
        }
    }
    rows.append(contentsOf: approvalDetailRows([], fullText: unmatched, locale: locale))
    if !placedCategories {
        rows.insert(contentsOf: categoryRows, at: 0)
    }
    return rows
}

/// The lines a compact chat approval card shows under its title (task
/// 718): the command or target itself, and the folder only when it is
/// not the owner's home folder. No category line: the title already
/// says what Max wants to do. A chunked shell command reads as one
/// command again; a sensitive target stays masked. The full detail
/// rows remain one tap away on the card, so nothing the owner allows
/// is hidden, only folded.
public func approvalCompactLines(
    details: [ApprovalDetail], locale: Locale
) -> [String] {
    var lines: [String] = []
    let commands = details.filter { $0.kind == "command" }
    if !commands.isEmpty {
        lines.append(commands.map(\.value).joined())
    } else if let target = details.first(where: {
        $0.label != "Category" && $0.label != "Folder"
    }) {
        lines.append(approvalDetailRows([target], locale: locale)[0].value)
    }
    if let folder = details.first(where: { $0.label == "Folder" }),
        !isHomeFolderPath(folder.value)
    {
        lines.append(folder.value)
    }
    return lines
}

/// Whether a folder path is the owner's home folder: "~", or one
/// component under /Users (the Mac) or /home. The engine sends the
/// Mac path, so the phone cannot compare against its own container.
public func isHomeFolderPath(_ path: String) -> Bool {
    let trimmed = path.hasSuffix("/") && path.count > 1 ? String(path.dropLast()) : path
    if trimmed == "~" { return true }
    let parts = trimmed.split(separator: "/")
    return parts.count == 2 && (parts[0] == "Users" || parts[0] == "home")
}

/// The detail rows the compact card shows when expanded: every row
/// except the category and a home folder, which the folded card also
/// leaves out (task 718).
public func approvalExpandedRows(
    details: [ApprovalDetail], fullText: [ApprovalFullTextRow] = [], locale: Locale
) -> [ApprovalDetailRow] {
    approvalDetailRows(
        details.filter {
            $0.label != "Category"
                && !($0.label == "Folder" && isHomeFolderPath($0.value))
        },
        fullText: fullText,
        locale: locale
    )
}

/// Which waiting approvals an inspector segment lists, in order: every
/// one but the approval whose chat card is on screen, which keeps its
/// one place in the chat (decision 3319). The approval the panel was
/// opened on is listed even then, so a notification or activity click
/// lands on its row.
public func inspectorListedApprovals(
    pending: [Approval], onScreenApprovalID: String?, highlightedApprovalID: String?
) -> [Approval] {
    pending.filter { $0.id != onScreenApprovalID || $0.id == highlightedApprovalID }
}
