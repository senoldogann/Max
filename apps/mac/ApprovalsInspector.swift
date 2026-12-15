import MaxKit
import SwiftUI

/// The Approvals inspector panel: the open chat's ask-first switch, the
/// approvals waiting for the owner, and the decided history under them.
///
/// The Mac form of the iOS Approvals segment, on the same `ApprovalsSession`
/// and presentation helpers. It lists the approvals whose chat card is
/// not on screen (decision 3319): the card in the chat is that
/// approval's one place, so the segment stands down for it unless the
/// panel was opened on it by name. It reloads while it is open, so an
/// approval a scheduled run raises with no chat open still lands here, and a decision
/// made from a notification moves its row into the history.
struct ApprovalsInspector: View {
    @Bindable var session: ApprovalsSession
    @Bindable var chatSession: ChatSession
    /// The approval the panel opened on, from an activity row or nothing for
    /// a plain open; its row scrolls into view and stands out.
    let highlightedApprovalID: String?
    /// The approval whose card is on screen in the open chat, if any.
    let onScreenApprovalID: String?
    /// The approval already scrolled to, so the 5 s reload never yanks the
    /// list back while the owner reads it.
    @State private var scrolledToHighlightedID: String?

    var body: some View {
        ScrollViewReader { proxy in
            List {
                Section {
                    askFirstRow
                }
                if let errorText = session.errorText {
                    Section {
                        MaxInlineError(message: errorText, action: retry)
                    }
                }
                if session.isLoading && !session.hasLoaded {
                    Section {
                        ProgressView()
                            .frame(maxWidth: .infinity)
                            .accessibilityLabel("Loading approvals")
                    }
                } else if session.hasLoaded {
                    if !visiblePending.isEmpty {
                        Section {
                            ForEach(visiblePending) { approval in
                                pendingRow(approval)
                            }
                        } header: {
                            sectionHeader("Waiting for you", showsScope: true)
                        }
                    } else if onScreenPending != nil {
                        Section {
                            MaxTheme.text(
                                "The waiting approval is in the chat.", style: .rowSubtitle
                            )
                            .accessibilityIdentifier("approval-on-screen-note")
                        }
                    }
                    Section {
                        if session.history.isEmpty {
                            MaxTheme.text("No approvals yet.", style: .rowSubtitle)
                        } else {
                            ForEach(session.history) { approval in
                                historyRow(approval)
                            }
                        }
                    } header: {
                        sectionHeader("History", showsScope: visiblePending.isEmpty)
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .background(MaxTheme.ColorToken.background.color)
            .onAppear { scrollToHighlighted(proxy) }
            .onChange(of: highlightedApprovalID) { _, _ in scrollToHighlighted(proxy) }
            .onChange(of: session.pending) { _, _ in scrollToHighlighted(proxy) }
        }
        // Keyed on the session, so the fresh one a reconnect builds polls
        // its own approvals instead of the ones the old client held.
        .task(id: ObjectIdentifier(session)) { await reloadWhileOpen() }
    }

    /// The waiting approvals this segment lists: every one but the
    /// card on screen, which keeps its place in the chat. The approval
    /// the panel was opened on is listed even then, so a notification
    /// or activity click lands on its row.
    private var visiblePending: [Approval] {
        inspectorListedApprovals(
            pending: session.pending,
            onScreenApprovalID: onScreenApprovalID,
            highlightedApprovalID: highlightedApprovalID
        )
    }

    /// The waiting approval standing down for its chat card, if any.
    private var onScreenPending: Approval? {
        guard let onScreenApprovalID, onScreenApprovalID != highlightedApprovalID
        else { return nil }
        return session.pending.first { $0.id == onScreenApprovalID }
    }

    /// A list's header. The first list under the switch also says that the
    /// lists, unlike the switch, hold approvals from every chat and
    /// scheduled job.
    private func sectionHeader(_ title: LocalizedStringResource, showsScope: Bool) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            // VoiceOver reads the title as written, not spelled out in capitals.
            MaxTheme.text(title, style: .sectionHeader)
                .accessibilityLabel(Text(title))
            if showsScope {
                MaxTheme.text("Approvals from every chat and scheduled job.", style: .caption)
                    .textCase(nil)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.top, 8)
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }

    /// Scrolls the highlighted approval into view, once its row is on screen.
    /// A plain open has no id, and an id that is already decided is in the
    /// history, so neither scrolls.
    private func scrollToHighlighted(_ proxy: ScrollViewProxy) {
        guard let highlightedApprovalID,
            highlightedApprovalID != scrolledToHighlightedID,
            visiblePending.contains(where: { $0.id == highlightedApprovalID })
        else { return }
        scrolledToHighlightedID = highlightedApprovalID
        withAnimation {
            proxy.scrollTo(highlightedApprovalID, anchor: .center)
        }
    }

    /// Reloads every 5 s while the panel is open, matching the notification
    /// poll, so waiting approvals appear without reopening the panel.
    private func reloadWhileOpen() async {
        while !Task.isCancelled {
            await session.load()
            try? await Task.sleep(for: .seconds(5))
        }
    }

    // MARK: - The ask-first switch

    private var askFirstRow: some View {
        VStack(alignment: .leading, spacing: 8) {
            Toggle(isOn: askFirst) {
                MaxTheme.text("Ask before risky actions", style: .body)
            }
            .toggleStyle(.switch)
            .disabled(!chatSession.canSetApprovalMode)
            .accessibilityIdentifier("ask-first-switch")
            MaxTheme.text(
                "Max asks before paying, sending, deleting or changing system settings in the open chat.",
                style: .caption
            )
            .fixedSize(horizontal: false, vertical: true)
            if let error = chatSession.approvalModeError {
                MaxTheme.verbatim(error, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 4)
    }

    /// The switch reads the open chat's mode and writes the other one through
    /// maxd; a failed write leaves the mode, and so the switch, as it was.
    /// With no chat open the mode is nil and the switch rests, while the
    /// waiting rows below still work for scheduled runs.
    private var askFirst: Binding<Bool> {
        Binding(
            get: { chatSession.approvalMode == .askRisky },
            set: { isOn in
                Task { await chatSession.setApprovalMode(isOn ? .askRisky : .fullAuto) }
            }
        )
    }

    // MARK: - Waiting and history

    /// One waiting approval. When the summary alone does not name the
    /// whole action, the card's detail rows stand in full before Allow
    /// (task 319 round 3): a notification's Open lands here.
    private func pendingRow(_ approval: Approval) -> some View {
        let presentation = approvalRowPresentation(for: approval)
        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 10) {
                ChatCardIcon(icon: presentation.icon)
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.verbatim(
                        approvalListTitle(for: approval, locale: .current), style: .body
                    )
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                    MaxTheme.verbatim(
                        approvalSourceText(for: approval, locale: .current), style: .caption
                    )
                    MaxTheme.verbatim(metaLine(approval), style: .caption)
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("approval-row-summary")
            // The full detail rows beside Allow, scrollable and never
            // truncated (review-424): a shell command is approved as
            // written, here as on the chat card.
            if let details = approval.details, !details.isEmpty {
                ApprovalDetailsView(categories: approval.categories, details: details)
            }
            if !approvalOffersAllow(approval) {
                MaxTheme.text(
                    localized("Max asks about an action this app does not know yet; update this app to allow it.", table: "Chat"),
                    style: .caption, color: .textSecondary
                )
                .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 8) {
                Button("Allow") {
                    Task {
                        await session.decide(
                            id: approval.id, allow: true,
                            scope: approval.scopeOffered ? .once : nil
                        )
                    }
                }
                .buttonStyle(MacPrimaryButtonStyle())
                .disabled(!approvalOffersAllow(approval))
                .accessibilityIdentifier("approval-row-allow")
                // The run grant (task 392): only where the engine
                // offered it, secondary, never the default button.
                if approval.scopeOffered {
                    Button("Allow for this run") {
                        Task {
                            await session.decide(id: approval.id, allow: true, scope: .run)
                        }
                    }
                    .buttonStyle(MacSecondaryButtonStyle())
                    .disabled(!approvalOffersAllow(approval))
                    .accessibilityIdentifier("approval-row-allow-run")
                }
                Button("Deny") {
                    Task { await session.decide(id: approval.id, allow: false) }
                }
                .buttonStyle(MacSecondaryButtonStyle())
                .accessibilityIdentifier("approval-row-deny")
            }
            .disabled(session.decidingIDs.contains(approval.id))
            if approval.scopeOffered {
                MaxTheme.text(
                    "Mac control only, until this run ends. Sending, deleting and payments still ask.",
                    style: .caption
                )
                .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 4)
        .id(approval.id)
        .listRowBackground(highlightBackground(for: approval.id))
    }

    /// The tint that marks the approval the panel opened on; other rows keep
    /// the list's own background.
    private func highlightBackground(for id: String) -> Color? {
        guard id == highlightedApprovalID else { return nil }
        return MaxTheme.ColorToken.statusBlue.color.opacity(MaxTheme.Spacing.sectionDotOpacity)
    }

    private func historyRow(_ approval: Approval) -> some View {
        let presentation = approvalRowPresentation(for: approval)
        return HStack(alignment: .top, spacing: 10) {
            ChatCardIcon(icon: presentation.icon)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(
                    approvalListTitle(for: approval, locale: .current), style: .body
                )
                    .fixedSize(horizontal: false, vertical: true)
                MaxTheme.verbatim(
                    approvalSourceText(for: approval, locale: .current), style: .caption
                )
                HStack(spacing: 6) {
                    MaxTheme.verbatim(
                        presentation.statusText, style: .caption,
                        color: presentation.statusColor
                    )
                    MaxTheme.verbatim(metaLine(approval), style: .caption)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }

    /// Every category the approval covers and the relative time, as one
    /// caption line.
    private func metaLine(_ approval: Approval) -> String {
        let categories = approvalCategoryLine(approval.categories, locale: .current)
        guard let date = approvalDisplayDate(approval) else {
            return categories
        }
        let time = relativeTimeText(date, now: .now, calendar: .current, locale: .current)
        return "\(categories) · \(time)"
    }
}
