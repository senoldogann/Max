import SwiftUI
import MaxKit

/// The profile sheet's Approvals segment: the open chat's ask-first switch
/// (when a chat is open), the approvals waiting for the owner, and the
/// decided history under them. It reloads each time the segment appears,
/// after every decision, and once for the session a reconnect builds.
struct ApprovalsSegment: View {

    @Bindable var session: ApprovalsSession
    /// The open chat whose ask-first switch heads the segment; nil when no
    /// chat session exists, and then the lists stand alone.
    let chatSession: ChatSession?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                if let chatSession {
                    AskFirstCard(chatSession: chatSession)
                }
                lists
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .task(id: ObjectIdentifier(session)) { await session.load() }
    }

    @ViewBuilder
    private var lists: some View {
        if session.isLoading && !session.hasLoaded {
            ProgressView()
                .frame(maxWidth: .infinity)
                .accessibilityLabel("Loading approvals")
        } else if let errorText = session.errorText, !session.hasLoaded {
            MaxStateView(
                icon: .alert, title: "Couldn’t load approvals", failure: errorText, action: retry
            )
        } else {
            if let errorText = session.errorText {
                MaxInlineError(message: errorText, action: retry)
            }
            if !session.pending.isEmpty {
                waitingSection
            }
            if !session.history.isEmpty {
                historySection
            } else if session.pending.isEmpty {
                MaxStateView(
                    icon: .shieldCheck, title: "No approvals yet",
                    message: "When Max asks before a risky step, your answer is kept here.",
                    action: nil
                )
                .padding(.top, MaxTheme.Spacing.sectionGap)
                .accessibilityIdentifier("approvals-empty")
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }

    // MARK: - Waiting and history

    private var waitingSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.text("Waiting for you", style: .rowTitle)
                .accessibilityAddTraits(.isHeader)
            ForEach(session.pending) { approval in
                PendingApprovalCard(
                    approval: approval,
                    isDeciding: session.decidingIDs.contains(approval.id)
                ) { allow in
                    Task { await session.decide(id: approval.id, allow: allow) }
                }
            }
        }
    }

    private var historySection: some View {
        VStack(alignment: .leading, spacing: 0) {
            MaxTheme.text("Approval history", style: .rowTitle)
                .accessibilityAddTraits(.isHeader)
            // The switch above is for the open chat only; these lists hold
            // approvals from every chat and scheduled job.
            MaxTheme.text("Approvals from every chat and scheduled job.", style: .caption)
                .padding(.top, 4)
            ForEach(session.history) { approval in
                ApprovalHistoryRow(approval: approval)
            }
        }
    }
}

/// The ask-first switch for the open chat, on a `surface` card, with what
/// it covers under it.
private struct AskFirstCard: View {
    @Bindable var chatSession: ChatSession

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Toggle(isOn: askFirst) {
                MaxTheme.text("Ask before risky actions", style: .body)
            }
            .tint(MaxTheme.ColorToken.statusGreen.color)
            .disabled(!chatSession.canSetApprovalMode)
            .accessibilityIdentifier("ask-first-switch")
            .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            )
            Group {
                MaxTheme.text(
                    "In the open chat, Max asks before paying, sending, deleting or changing system settings.",
                    style: .caption
                )
                if let error = chatSession.approvalModeError {
                    MaxTheme.verbatim(error, style: .caption)
                }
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
}

/// One approval waiting for the owner: what Max asks, the engine's summary,
/// which chat or scheduled job asked and when, and Deny and Allow as two
/// equal capsules. An approval in a category this build does not know can
/// only be denied, the same rule as the chat card. When the summary alone
/// does not name the whole action, the card's detail rows stand in full
/// before Allow (task 319 round 3): a notification's Open lands here.
private struct PendingApprovalCard: View {
    let approval: Approval
    let isDeciding: Bool
    let onDecide: (Bool) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                ChatCardIcon(icon: approvalRowPresentation(for: approval).icon)
                ApprovalRowText(approval: approval, meta: askedText, dot: nil)
            }
            // The full detail rows beside Allow, scrollable and never
            // truncated (review-424): a shell command is approved as
            // written, here as on the chat card.
            if let details = approval.details, !details.isEmpty {
                ApprovalDetailsView(approvalID: approval.id, categories: approval.categories, details: details, fullText: approval.fullText ?? [], onDecide: onDecide)
            }
            HStack(spacing: 8) {
                ChatCardButton(title: "Deny", fill: .surfaceMuted, ink: .textPrimary) { onDecide(false) }
                    .accessibilityIdentifier("approval-row-deny")
                ChatCardButton(title: "Allow", fill: .userBubble, ink: .background) { onDecide(true) }
                    .disabled(!offersAllow || !fullTextGateOpen)
                    .opacity(offersAllow && fullTextGateOpen ? 1 : 0.4)
                    .accessibilityHint(
                        fullTextGateOpen
                            ? Text(verbatim: "") : Text(localized("Read the full text to allow.", table: "Approvals"))
                    )
                    .accessibilityIdentifier("approval-row-allow")
            }
            .disabled(isDeciding)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private var offersAllow: Bool {
        approvalOffersAllow(approval)
    }

    /// Whether every cut full-text row was read whole (task 361).
    private var fullTextGateOpen: Bool {
        approvalFullTextGateOpen(approvalID: approval.id, details: approval.details ?? [], fullText: approval.fullText ?? [])
    }

    /// When Max asked, or nothing when maxd sent a time that does not parse.
    private var askedText: String {
        guard let date = approvalDisplayDate(approval) else { return "" }
        return relativeTimeText(date, now: .now, calendar: .current, locale: .current)
    }
}

/// One decided approval, straight on the background like the other lists:
/// the category tile, then the row text with its status.
private struct ApprovalHistoryRow: View {
    let approval: Approval

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            ChatCardIcon(icon: approvalRowPresentation(for: approval).icon)
            ApprovalRowText(
                approval: approval,
                target: approvalTargetText(for: approval),
                meta: approvalStatusLine(for: approval, now: .now, calendar: .current, locale: .current),
                dot: approvalRowPresentation(for: approval).statusColor
            )
        }
        .padding(.vertical, 12)
        .accessibilityElement(children: .combine)
    }
}

/// The words of one approval row: the localized question, the site or
/// app a decided approval touched, the chat or scheduled job it came
/// from, and a last caption (the time, or the status and time) after an
/// optional status dot. The engine's English summary is never shown.
private struct ApprovalRowText: View {
    let approval: Approval
    var target: String? = nil
    let meta: String
    let dot: MaxTheme.ColorToken?

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.verbatim(approvalListTitle(for: approval, locale: .current), style: .body)
            if let target {
                MaxTheme.verbatim(target, style: .caption)
                    .lineLimit(1)
            }
            MaxTheme.verbatim(approvalSourceText(for: approval, locale: .current), style: .caption)
                .lineLimit(1)
            if !meta.isEmpty {
                HStack(spacing: 6) {
                    if let dot {
                        Circle()
                            .fill(dot.color)
                            .frame(width: 6, height: 6)
                            .accessibilityHidden(true)
                    }
                    MaxTheme.verbatim(meta, style: .caption)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
