import SwiftUI
import MaxKit

/// The profile sheet's Approvals segment: the open chat's ask-first switch,
/// the approvals waiting for the owner, and the decided history under them.
/// It reloads each time the segment appears and after every decision.
struct ApprovalsSegment: View {

    @Bindable var session: ApprovalsSession
    @Bindable var chatSession: ChatSession

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                askFirstCard
                // The switch above is for the open chat only; the lists
                // below hold approvals from every chat and scheduled job.
                MaxTheme.text(
                    "Approvals from every chat and scheduled job.", style: .caption
                )
                if let errorText = session.errorText {
                    errorLine(errorText)
                }
                if session.isLoading && !session.hasLoaded {
                    ProgressView()
                        .frame(maxWidth: .infinity)
                        .accessibilityLabel("Loading approvals")
                } else if session.hasLoaded {
                    if !session.pending.isEmpty {
                        waitingSection
                    }
                    historySection
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .task { await session.load() }
    }

    // MARK: - The ask-first switch

    private var askFirstCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: 0) {
                Toggle(isOn: askFirst) {
                    MaxTheme.text("Ask before risky actions", style: .body)
                }
                .tint(MaxTheme.ColorToken.statusGreen.color)
                .disabled(!chatSession.canSetApprovalMode)
                .accessibilityIdentifier("ask-first-switch")
                .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            }
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            )
            MaxTheme.text(
                "Max asks before paying, sending, deleting or changing system settings in the open chat.",
                style: .caption
            )
            if let error = chatSession.approvalModeError {
                MaxTheme.verbatim(error, style: .caption, color: .destructive)
                    .textSelection(.enabled)
            }
        }
    }

    /// The switch reads the open chat's mode and writes the other one through
    /// maxd; a failed write leaves the mode, and so the switch, as it was.
    private var askFirst: Binding<Bool> {
        Binding(
            get: { chatSession.approvalMode == .askRisky },
            set: { isOn in
                Task { await chatSession.setApprovalMode(isOn ? .askRisky : .fullAuto) }
            }
        )
    }

    // MARK: - Waiting and history

    private var waitingSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.text("Waiting for you", style: .sectionHeader)
            ForEach(session.pending) { approval in
                pendingCard(approval)
            }
        }
    }

    private func pendingCard(_ approval: Approval) -> some View {
        let presentation = approvalRowPresentation(for: approval)
        return VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                ChatCardIcon(icon: presentation.icon)
                VStack(alignment: .leading, spacing: 4) {
                    MaxTheme.verbatim(approval.summary, style: .body)
                        .textSelection(.enabled)
                    MaxTheme.verbatim(
                        approvalSourceText(for: approval, locale: .current), style: .caption
                    )
                    MaxTheme.verbatim(metaLine(approval), style: .caption)
                }
            }
            .accessibilityElement(children: .combine)
            VStack(spacing: 4) {
                ChatCardButton(title: "Allow", fill: .link, ink: nil) {
                    Task { await session.decide(id: approval.id, allow: true) }
                }
                Button {
                    Task { await session.decide(id: approval.id, allow: false) }
                } label: {
                    MaxTheme.text("Deny", style: .body, color: .textPrimary)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            .disabled(session.decidingIDs.contains(approval.id))
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private var historySection: some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.text("History", style: .sectionHeader)
            if session.history.isEmpty {
                MaxTheme.text("No approvals yet.", style: .rowSubtitle)
            } else {
                VStack(spacing: 0) {
                    ForEach(session.history) { approval in
                        historyRow(approval)
                        if approval.id != session.history.last?.id {
                            Divider()
                                .overlay(MaxTheme.ColorToken.separator.color)
                                .padding(.leading, MaxTheme.Spacing.rowIconColumn + 12)
                        }
                    }
                }
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .background(
                    MaxTheme.ColorToken.surface.color,
                    in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                )
            }
        }
    }

    private func historyRow(_ approval: Approval) -> some View {
        let presentation = approvalRowPresentation(for: approval)
        return HStack(alignment: .top, spacing: 12) {
            ChatCardIcon(icon: presentation.icon)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(approval.summary, style: .body)
                MaxTheme.verbatim(
                    approvalSourceText(for: approval, locale: .current), style: .caption
                )
                HStack(spacing: 6) {
                    MaxTheme.verbatim(
                        presentation.statusText, style: .caption, color: presentation.statusColor
                    )
                    MaxTheme.verbatim(metaLine(approval), style: .caption)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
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

    private func errorLine(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.verbatim(text, style: .caption, color: .destructive)
                .textSelection(.enabled)
            Button("Try again") {
                Task { await session.load() }
            }
            .disabled(session.isLoading)
        }
    }
}
