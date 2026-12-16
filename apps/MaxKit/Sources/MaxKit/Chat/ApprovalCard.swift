import SwiftUI

/// The small card Max shows in the chat before a risky action (task
/// 718): one line of title, the command or target in monospaced text
/// folded to two lines, and Allow and Deny. Tapping the target
/// unfolds every detail row, so what the owner allows is never
/// hidden, only folded; VoiceOver always hears the full target. No
/// shield tile, no category row, and no folder row while the folder
/// is the owner's home folder.
/// A card carrying the per-site Web offer (task 246) also offers always
/// allowing that exact `scheme://host`; the option names the address it
/// would store, never a bare host, so it cannot read as covering
/// subdomains or the other scheme.
///
/// Once decided the card folds away: an allowed approval has no row
/// in the chat at all (`chatTimelineRows`), and a denied or expired
/// one is a single muted line. The same card serves the iPhone chat
/// and the Mac chat column, so both fold the same way.
///
/// The title is worded here from the engine's closed title kind and
/// its typed arguments; the engine's English debug summary is never
/// shown. Detail values are untrusted text, so they render verbatim,
/// never as Markdown or links, and a sensitive row renders as a mask
/// whatever value arrived. An unknown category is a neutral card
/// with only Deny enabled: this build cannot describe the action, so
/// it never offers to allow it.
public struct ApprovalCard: View {
    private let approval: ChatApproval
    private let onDecide: (ApprovalCardDecision) -> Void
    @Environment(\.locale) private var locale
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isExpanded = false

    public init(
        approval: ChatApproval, onDecide: @escaping (ApprovalCardDecision) -> Void
    ) {
        self.approval = approval
        self.onDecide = onDecide
    }

    public var body: some View {
        switch approval.status {
        case .pending:
            pendingCard
        case .allowed:
            // Folded away; the timeline gives it no row. A preview or
            // a stale row renders nothing rather than a decided card.
            EmptyView()
        case .denied, .expired, .unknown:
            decidedLine
        }
    }

    private var title: String {
        approvalTitleText(
            key: approval.titleKey,
            args: approval.titleArgs,
            category: approval.category,
            locale: locale
        )
    }

    /// One muted line for a refused approval, so the owner sees why
    /// Max stopped without the whole card staying in the chat.
    private var decidedLine: some View {
        MaxTheme.verbatim(
            "\(decidedWord): \(title)", style: .caption, color: .textSecondary
        )
        .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityIdentifier("approval-card-decided")
        .accessibilityLabel("\(decidedWord): \(title)")
    }

    private var decidedWord: String {
        switch approval.status {
        case .denied:
            return String(localized: "Denied", table: "Shared", bundle: .module)
        case .expired:
            return String(localized: "Expired", table: "Shared", bundle: .module)
        default:
            return String(localized: "Unknown", table: "Shared", bundle: .module)
        }
    }

    private var pendingCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.verbatim(title, style: .rowTitle)
                // One line at reading sizes; larger type wraps
                // instead of clipping.
                .lineLimit(dynamicTypeSize > .large || approval.titleKey == .webFetchSend ? nil : 1)
                .accessibilityIdentifier("approval-card-title")
            ApprovalReasonLine(reason: approval.askReason)
            target
            if isExpanded {
                expandedRows
            }
            ApprovalFullTextReader(
                approvalID: approval.id, details: approval.details,
                fullText: approval.fullText,
                onDecide: { allow in onDecide(allow ? .allow : .deny) }
            )
            if !offersAllow {
                MaxTheme.text(
                    localized("Max asks about an action this app does not know yet; update this app to allow it.", table: "Chat"),
                    style: .caption, color: .textSecondary
                )
            }
            buttons
            if let error = approval.decisionError {
                MaxTheme.verbatim(error, style: .caption)
                    .textSelection(.enabled)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .chatCardSurface(stroke: false)
    }

    /// The command or target, folded to two lines; a tap unfolds the
    /// full detail rows below it.
    @ViewBuilder
    private var target: some View {
        let lines = approvalCompactLines(details: approval.details, locale: locale)
        if !lines.isEmpty {
            Button {
                if reduceMotion {
                    isExpanded.toggle()
                } else {
                    withAnimation { isExpanded.toggle() }
                }
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                        MaxTheme.verbatim(line, style: .code, color: .textSecondary)
                            .lineLimit(isExpanded || dynamicTypeSize.isAccessibilitySize ? nil : 2)
                            .truncationMode(.tail)
                            .multilineTextAlignment(.leading)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("approval-card-target")
            .accessibilityLabel(lines.joined(separator: "\n"))
            .accessibilityValue(isExpanded ? "expanded" : "collapsed")
        }
    }

    /// Every detail row but the category and a home folder, whole
    /// and selectable: the folded target unfolds to the exact text
    /// the owner is allowing.
    private var expandedRows: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(
                Array(
                    approvalExpandedRows(details: approval.details, fullText: approval.fullText, locale: locale)
                        .enumerated()
                ),
                id: \.offset
            ) { _, row in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    MaxTheme.verbatim(row.label, style: .caption)
                        .frame(width: 72, alignment: .leading)
                    MaxTheme.verbatim(row.value, style: .caption, color: .textPrimary)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                    Spacer(minLength: 0)
                }
                .accessibilityElement(children: .combine)
            }
        }
        .accessibilityIdentifier("approval-card-details")
    }

    /// Whether the approval offers Allow (`approvalOffersAllow`): when
    /// a covered category is one this build does not know, the card
    /// is neutral and only Deny is enabled, however specific the
    /// primary category is.
    private var offersAllow: Bool {
        approvalOffersAllow(approval)
    }

    /// Whether every cut full-text row was read whole (task 361).
    private var fullTextGateOpen: Bool {
        approvalFullTextGateOpen(approvalID: approval.id, details: approval.details, fullText: approval.fullText)
    }

    private var buttons: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Button {
                    onDecide(.deny)
                } label: {
                    MaxTheme.text(localized("Deny", table: "Chat"), style: .body, color: .textPrimary)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .maxPointerCursor()
                .disabled(approval.isDeciding)
                .accessibilityIdentifier("approval-card-deny")
                ChatCardButton(title: localized("Allow", table: "Shared"), fill: .link, ink: nil) {
                    onDecide(.allow)
                }
                .disabled(approval.isDeciding || !offersAllow || !fullTextGateOpen)
                .accessibilityHint(
                    fullTextGateOpen
                        ? Text(verbatim: "") : Text(localized("Read the full text to allow.", table: "Approvals"))
                )
                .accessibilityIdentifier("approval-card-allow")
            }
            // The run grant (task 392): only where the engine offered it,
            // quieter than Allow, never the accent.
            if approval.scopeOffered {
                ChatCardButton(
                    title: localized("Allow for this run", table: "Chat"),
                    fill: .surfaceMuted, ink: .textPrimary
                ) { onDecide(.allowForRun) }
                .disabled(approval.isDeciding || !offersAllow || !fullTextGateOpen)
                .accessibilityIdentifier("approval-card-allow-run")
                MaxTheme.text(
                    localized("Mac control only, until this run ends. Sending, deleting and payments still ask.", table: "Chat"),
                    style: .caption, color: .textSecondary
                )
            }
            if offersAllow, let site = approval.alwaysAllowSite {
                ChatCardButton(
                    title: localized("Always allow \(site)", table: "Chat"),
                    fill: .surfaceMuted, ink: .textPrimary
                ) { onDecide(.alwaysAllowSite) }
                .disabled(approval.isDeciding || !offersAllow || !fullTextGateOpen)
                .accessibilityIdentifier("approval-card-always-allow-site")
                MaxTheme.text(
                    localized(
                        "Only this exact address. Subdomains and the other scheme still ask, and you can remove it in Permissions.",
                        table: "Chat"
                    ),
                    style: .caption, color: .textSecondary
                )
                .accessibilityIdentifier("approval-card-always-allow-site-note")
            }
        }
    }
}
