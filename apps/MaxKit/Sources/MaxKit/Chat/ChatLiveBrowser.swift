import Foundation

/// The browser tools, as the engine names them, after the `mcp__max__` prefix is stripped.
/// The one list: `isBrowserTool` and `actionKind(forTool:)` both read it.
public let browserToolNames: Set<String> = [
    "browser_navigate", "browser_look", "browser_find", "browser_act", "browser_check",
]

/// The desktop tools, as the engine names them, after the `mcp__max__` prefix is stripped,
/// mirroring the engine's desktop tools in `TOOL_ACTION_KINDS`. The one list:
/// `isDesktopTool`, the live card and the watch button, and `actionKind(forTool:)` all read
/// it, so a tool added here shows the desktop picture and its status words together.
public let desktopToolNames: Set<String> = ["desktop_look", "desktop_search", "desktop_act"]

public func isBrowserTool(_ bareName: String) -> Bool {
    browserToolNames.contains(bareName)
}

public func isDesktopTool(_ bareName: String) -> Bool {
    desktopToolNames.contains(bareName)
}

/// The host of the URL in a `browser_navigate` call's arguments, or nil when there is none.
///
/// Only the host is kept: the path and query never reach the screen, so a
/// tracking query or a signed URL cannot leak into a caption.
public func browserHost(fromArgumentsJSON argumentsJSON: String?) -> String? {
    guard let argumentsJSON, let data = argumentsJSON.data(using: .utf8),
        let arguments = try? JSONDecoder().decode(NavigateArguments.self, from: data),
        let host = URL(string: arguments.url)?.host, !host.isEmpty
    else { return nil }
    return host
}

private struct NavigateArguments: Decodable {
    var url: String
}

/// The action kind of one tool, mirroring the engine's `TOOL_ACTION_KINDS`.
///
/// Nil for a tool with no kind: the status line stays empty rather than
/// showing a tool id, and a tool the engine adds later gets its words
/// from the engine mapping first.
public func actionKind(forTool name: String) -> ActivityActionKind? {
    let bare = bareToolName(name)
    if bare == "web_search" || isBrowserTool(bare) { return .browsedWeb }
    if isDesktopTool(bare) { return .usedMac }
    if bare == "subagent" { return .startedSubagent }
    return toolActionKinds[bare]
}

/// The rest of the engine's `TOOL_ACTION_KINDS`
/// (`engine/src/maxd/activity/actions.py`), mirrored so a refused
/// step can name its action in plain words (task 806) and the live
/// status line can word every tool, not only the browser and
/// desktop ones. A tool missing here has no label yet: the refused
/// row falls back to the tool name and logs the gap.
private let toolActionKinds: [String: ActivityActionKind] = [
    "apple_script": .usedMac, "ask_owner": .replied,
    "browser_action_run": .browsedWeb, "browser_action_save": .browsedWeb,
    "browser_console": .browsedWeb, "browser_create_login": .browsedWeb,
    "browser_extension_list": .browsedWeb, "browser_extension_load": .browsedWeb,
    "browser_extension_remove": .browsedWeb, "browser_extract": .browsedWeb,
    "browser_history": .browsedWeb, "browser_links": .browsedWeb,
    "browser_network": .browsedWeb, "browser_screenshot": .browsedWeb,
    "browser_tabs": .browsedWeb, "browser_upload": .browsedWeb,
    "browser_viewport": .browsedWeb, "browser_wait_text": .browsedWeb,
    "calendar_create_event": .usedMac, "calendar_events": .usedMac,
    "contacts_lookup": .usedMac, "desktop_apps": .usedMac,
    "desktop_clipboard_read": .usedMac, "desktop_clipboard_write": .usedMac,
    "desktop_point": .usedMac, "file_edit": .usedMac, "file_list": .usedMac,
    "file_read": .usedMac, "file_trash": .usedMac, "file_undo": .usedMac,
    "file_write": .usedMac, "fill_secret": .browsedWeb, "find_help": .replied,
    "flight_search": .browsedWeb, "generate_image": .replied,
    "goal_create": .updatedGoals, "goal_list": .readGoals,
    "goal_update_progress": .updatedGoals, "history_search": .browsedWeb,
    "mail_draft": .usedMac, "mail_read": .usedMac, "mail_search": .usedMac,
    "message_draft": .usedMac,
    "memory_append": .updatedMemory, "memory_edit": .updatedMemory,
    "memory_recall": .readMemory, "memory_write": .updatedMemory,
    "messages_read": .usedMac, "messages_send": .usedMac,
    "one_time_code": .usedMac, "present_items": .replied,
    "present_page": .replied, "reminders_create": .usedMac,
    "reminders_list": .usedMac, "request_owner_help": .replied,
    "request_secret": .replied, "safari_act": .browsedWeb,
    "safari_open": .browsedWeb, "safari_read": .browsedWeb,
    "schedule_create": .updatedGoals, "schedule_delete": .updatedGoals,
    "schedule_list": .readGoals, "shell_kill": .usedMac,
    "shell_poll": .usedMac, "shell_run": .usedMac, "vault_list": .browsedWeb,
    "watch_video": .browsedWeb, "web_fetch": .browsedWeb,
]

/// Whether the live browser card shows as the transcript's last item: this
/// run used the browser and is still going, or is waiting on the owner.
///
/// A run from another chat never reaches this transcript, so its card
/// never shows here; a run that used the browser earlier but has ended
/// or was stopped has `isRunning` false, so its card is gone.
public func showsLiveBrowserCard(_ transcript: ChatTranscript) -> Bool {
    liveWatchKind(for: transcript) == .browser
}

/// Whether the live desktop card shows as the transcript's last item: this
/// run used the Mac and is still going, and the browser card is not the
/// picture the run offers (`liveWatchKind`), so one card shows at a time.
public func showsLiveDesktopCard(_ transcript: ChatTranscript) -> Bool {
    liveWatchKind(for: transcript) == .desktop
}

/// The desktop card's step words: the Mac action in the present tense.
/// Nil when the run never used the Mac.
public func liveDesktopStepText(for transcript: ChatTranscript, locale: Locale) -> String? {
    guard transcript.desktopUsedInRun else { return nil }
    return liveActionText(for: .usedMac, host: nil, locale: locale)
}

/// One action kind in words, in the present tense, for the live status line
/// and the browser card. `host` names the page for `browsedWeb`; nil when
/// the run has not navigated. Nil for `replied`: a reply in progress is
/// not an action, and the typing dots already say Max is writing. Nil for
/// an unknown kind too: the line stays empty rather than showing a word
/// the owner cannot act on.
public func liveActionText(for kind: ActivityActionKind, host: String?, locale: Locale) -> String? {
    func word(_ key: String.LocalizationValue) -> String {
        String(
            localized: LocalizedStringResource(key, table: activityActionsTable, locale: locale, bundle: .module)
        )
    }
    switch kind {
    case .browsedWeb:
        if let host { return word("Browsing \(host)") }
        return word("Browsing the web")
    case .usedMac: return word("Using your Mac")
    case .readGoals: return word("Looking at your goals")
    case .updatedGoals: return word("Updating your goals")
    case .readMemory: return word("Looking at past chats")
    case .updatedMemory: return word("Updating its memory")
    case .startedSubagent: return word("Starting a helper")
    case .replied: return nil
    case .unknown: return nil
    }
}

/// The card's step words: the browser action in the present tense, with the
/// host when the run navigated. Nil when the run never used the browser.
public func liveBrowserStepText(for transcript: ChatTranscript, locale: Locale) -> String? {
    guard transcript.browserUsedInRun else { return nil }
    return liveActionText(for: .browsedWeb, host: transcript.browserHost, locale: locale)
}

/// One line under the avatar's name pill, or nil when there is nothing to say.
public struct ChatStatusLine: Equatable, Sendable {
    public var text: String
    /// Whether the run waits on the owner: the line takes the accent color.
    public var needsApproval: Bool
    /// Whether tapping the line scrolls to the pending card it stands
    /// for. Only the waiting caption does; a normal status is not a
    /// button.
    public var scrollsToPendingCard: Bool
    /// Whether a run is actively working behind the words: only then
    /// does the line wear the shimmer sweep (task 902). A waiting or
    /// disconnected line is static.
    public var isRunActive: Bool

    public init(
        text: String, needsApproval: Bool, scrollsToPendingCard: Bool,
        isRunActive: Bool = false
    ) {
        self.text = text
        self.needsApproval = needsApproval
        self.scrollsToPendingCard = scrollsToPendingCard
        self.isRunActive = isRunActive
    }
}

/// The status line for a transcript, in the given locale.
///
/// One place per thing (decision 3317): while the pending card itself is
/// on screen, the caption reads the normal status, because the card
/// already says what it waits for. The waiting caption ("Information
/// needed" / "Approval needed", in the accent color, tapping it scrolls
/// to the card) shows only while the card is scrolled out of view. A
/// running tool says its kind in words, never its tool id. A reply in
/// progress and an idle chat say nothing: the typing dots and the empty
/// chrome already say that.
public func chatStatusLine(
    for transcript: ChatTranscript, pendingCardVisible: Bool, locale: Locale
) -> ChatStatusLine? {
    if !pendingCardVisible, transcript.hasPendingSecretRequest || transcript.hasPendingHelp {
        return ChatStatusLine(
            text: String(
                localized: LocalizedStringResource(
                    "Information needed", table: "Chat", locale: locale, bundle: .module)
            ),
            needsApproval: true,
            scrollsToPendingCard: true
        )
    }
    if !pendingCardVisible, transcript.hasPendingApproval {
        return ChatStatusLine(
            text: String(
                localized: LocalizedStringResource("Approval needed", table: "Shared", locale: locale, bundle: .module)
            ),
            needsApproval: true,
            scrollsToPendingCard: true
        )
    }
    guard transcript.isRunning, let tool = transcript.activeToolName,
        let text = liveToolText(forTool: tool, host: transcript.browserHost, locale: locale)
    else { return nil }
    // The words stay while a visible card waits (decision 3317), but the
    // shimmer stops: Max is paused for the owner, not working (task 918).
    let waitsOnOwner =
        transcript.hasPendingApproval || transcript.hasPendingSecretRequest
        || transcript.hasPendingHelp
    return ChatStatusLine(
        text: text, needsApproval: false, scrollsToPendingCard: false,
        isRunActive: !waitsOnOwner)
}

/// The waiting-on-the-owner line on its own, for a status surface that
/// also carries approvals asked in other chats: the words stay the one
/// wording wherever the line shows.
public func approvalNeededStatusLine(locale: Locale) -> ChatStatusLine {
    ChatStatusLine(
        text: String(
            localized: LocalizedStringResource("Approval needed", table: "Shared", locale: locale, bundle: .module)
        ),
        needsApproval: true,
        scrollsToPendingCard: true
    )
}

/// What tapping an "Approval needed" status line does. The card in the
/// open chat is the one place that approval is decided, so the tap
/// scrolls to it; only an approval asked in another chat opens the
/// approvals list, which is where that card lives.
public enum ApprovalStatusTap: Equatable, Sendable {
    case scrollToCard
    case openApprovals
    case none
}

/// The tap for a status line over the open chat, given whether a card
/// waits in it out of view and how many approvals wait in other chats.
/// A card on screen is not passed as waiting: the card itself is the
/// one place then, and only another chat's approval takes the tap.
public func approvalStatusTap(
    hasPendingInOpenChat: Bool, pendingApprovalsElsewhere: Int
) -> ApprovalStatusTap {
    if hasPendingInOpenChat { return .scrollToCard }
    return pendingApprovalsElsewhere > 0 ? .openApprovals : .none
}

/// The running tool in words, in the present tense. A web search (the
/// provider's own, `web_search`) says it searches, never which page the
/// browser last showed; it shares `browsedWeb` with the browser tools only
/// in the past-tense activity row.
func liveToolText(forTool name: String, host: String?, locale: Locale) -> String? {
    if bareToolName(name) == "web_search" {
        return String(
            localized: LocalizedStringResource(
                "Searching the web", table: activityActionsTable, locale: locale, bundle: .module)
        )
    }
    guard let kind = actionKind(forTool: name) else { return nil }
    return liveActionText(for: kind, host: host, locale: locale)
}
