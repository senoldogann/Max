import MaxKit
import SwiftUI

/// The Approvals inspector panel: the open chat's ask-first switch, the
/// approvals waiting for the owner as cards, and the decided history
/// under them, in one scroll column like the other segments.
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
    /// a plain open; its card scrolls into view and stands out.
    let highlightedApprovalID: String?
    /// The approval whose card is on screen in the open chat, if any.
    let onScreenApprovalID: String?
    /// The approval already scrolled to, so the 5 s reload never yanks the
    /// list back while the owner reads it.
    @State private var scrolledToHighlightedID: String?

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    askFirstRow
                    if let errorText = session.errorText {
                        MaxInlineError(message: errorText, action: retry)
                    }
                    if session.isLoading && !session.hasLoaded {
                        ProgressView()
                            .frame(maxWidth: .infinity)
                            .accessibilityLabel("Loading approvals")
                    } else if session.hasLoaded {
                        waitingSection
                        historySection
                    }
                }
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.bottom, MaxTheme.Spacing.screenMargin)
            }
            .background(MaxTheme.ColorToken.background.color)
            .accessibilityIdentifier("inspector-approvals")
            .onAppear { scrollToHighlighted(proxy) }
            .onChange(of: highlightedApprovalID) { _, _ in scrollToHighlighted(proxy) }
            .onChange(of: session.pending) { _, _ in scrollToHighlighted(proxy) }
        }
        // Keyed on the session, so the fresh one a reconnect builds polls
        // its own approvals instead of the ones the old client held.
        .task(id: ObjectIdentifier(session)) { await reloadWhileOpen() }
    }

    @ViewBuilder
    private var waitingSection: some View {
        if !visiblePending.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                sectionHeader("Waiting for you", showsScope: true)
                ForEach(visiblePending) { approval in
                    PendingApprovalCard(
                        approval: approval,
                        isDeciding: session.decidingIDs.contains(approval.id),
                        density: .mac,
                        isHighlighted: approval.id == highlightedApprovalID
                    ) { decision in
                        Task {
                            await session.decide(
                                id: approval.id, allow: decision.allow, scope: decision.scope,
                                alwaysAllowSite: decision.alwaysAllowSite
                            )
                        }
                    }
                    .id(approval.id)
                }
            }
        } else if onScreenPending != nil {
            MaxCompactStateView(
                icon: .shieldCheck, title: "The waiting approval is in the chat."
            )
            .accessibilityIdentifier("approval-on-screen-note")
        }
    }

    private var historySection: some View {
        VStack(alignment: .leading, spacing: 0) {
            sectionHeader("History", showsScope: visiblePending.isEmpty)
            if session.history.isEmpty {
                MaxCompactStateView(icon: .shieldCheck, title: "No approvals yet.")
                    .accessibilityIdentifier("approvals-empty")
            } else {
                ForEach(session.history) { approval in
                    historyRow(approval)
                }
            }
        }
    }

    /// The waiting approvals this segment lists: every one but the
    /// card on screen, which keeps its place in the chat. The approval
    /// the panel was opened on is listed even then, so a notification
    /// or activity click lands on its card.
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

    /// A section's header; the first also names the lists' scope.
    private func sectionHeader(_ title: LocalizedStringResource, showsScope: Bool) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            MaxTheme.text(title, style: .rowTitle)
                .accessibilityAddTraits(.isHeader)
            if showsScope {
                MaxTheme.text("Approvals from every chat and scheduled job.", style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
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
            .maxPointerCursor()
            .tint(MaxTheme.ColorToken.statusGreen.color)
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

    private func historyRow(_ approval: Approval) -> some View {
        let presentation = approvalRowPresentation(for: approval)
        return HStack(alignment: .top, spacing: 10) {
            ChatCardIcon(icon: presentation.icon)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(
                    approvalListTitle(for: approval, locale: .current), style: .body
                )
                    .fixedSize(horizontal: false, vertical: true)
                if let target = approvalTargetText(for: approval) {
                    MaxTheme.verbatim(target, style: .caption)
                        .lineLimit(1)
                }
                MaxTheme.verbatim(
                    approvalSourceText(for: approval, locale: .current), style: .caption
                )
                HStack(spacing: 6) {
                    Circle()
                        .fill(presentation.statusDot.color)
                        .frame(width: 6, height: 6)
                        .accessibilityHidden(true)
                    MaxTheme.verbatim(presentation.statusText, style: .caption)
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
