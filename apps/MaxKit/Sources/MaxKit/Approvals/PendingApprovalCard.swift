import SwiftUI

/// One approval waiting for the owner, as a card: what Max asks, which
/// chat or scheduled job asked, the detail rows, and Deny and Allow as
/// two equal capsules in that order — the one treatment on the iPhone
/// profile and in the Mac inspector, at each platform's density. An
/// unknown category can only be denied, and says why Allow rests. When the
/// summary alone does not name the whole action, the detail rows stand in
/// full before Allow (task 319 round 3): a notification's Open lands here.
public struct PendingApprovalCard: View {
    /// The iPhone's 44 pt capsules, or the Mac's 28 pt ones.
    public enum Density {
        case phone
        case mac

        var padding: CGFloat { self == .phone ? MaxTheme.Spacing.screenMargin : 12 }
        var spacing: CGFloat { self == .phone ? 12 : 10 }
        var buttonHeight: CGFloat { self == .phone ? 44 : 28 }
    }

    private let approval: Approval
    private let isDeciding: Bool
    private let density: Density
    private let isHighlighted: Bool
    private let onDecide: (ApprovalCardDecision) -> Void

    public init(
        approval: Approval, isDeciding: Bool, density: Density = .phone,
        isHighlighted: Bool = false, onDecide: @escaping (ApprovalCardDecision) -> Void
    ) {
        self.approval = approval
        self.isDeciding = isDeciding
        self.density = density
        self.isHighlighted = isHighlighted
        self.onDecide = onDecide
    }

    public var body: some View {
        let offersAllow = approvalOffersAllow(approval)
        return VStack(alignment: .leading, spacing: density.spacing) {
            HStack(alignment: .top, spacing: 12) {
                ChatCardIcon(icon: approvalRowPresentation(for: approval).icon)
                ApprovalRowText(approval: approval, meta: metaLine)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("approval-row-summary")
            ApprovalReasonLine(reason: approval.askReason)
            // Full detail rows, never truncated (review-424).
            if let details = approval.details, !details.isEmpty {
                ApprovalDetailsView(
                    approvalID: approval.id, categories: approval.categories, details: details,
                    fullText: approval.fullText ?? [],
                    onDecide: { allow in onDecide(allow ? .allow : .deny) }
                )
            }
            if !offersAllow {
                MaxTheme.text(
                    localized("Max asks about an action this app does not know yet; update this app to allow it.", table: "Chat"),
                    style: .caption, color: .textSecondary
                )
                .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 8) {
                ChatCardButton(
                    title: localized("Deny", table: "Chat"), fill: .surfaceMuted,
                    ink: .textPrimary, height: density.buttonHeight
                ) { onDecide(.deny) }
                .accessibilityIdentifier("approval-row-deny")
                ChatCardButton(
                    title: localized("Allow", table: "Shared"), fill: .userBubble,
                    ink: .background, height: density.buttonHeight
                ) { onDecide(.allow) }
                .disabled(!offersAllow || !fullTextGateOpen)
                .opacity(offersAllow && fullTextGateOpen ? 1 : 0.4)
                .accessibilityHint(
                    fullTextGateOpen
                        ? Text(verbatim: "") : Text(localized("Read the full text to allow.", table: "Approvals"))
                )
                .accessibilityIdentifier("approval-row-allow")
            }
            .disabled(isDeciding)
            // The run grant (task 392): only where the engine offered it,
            // quieter than Allow, with its limits named under it.
            if approval.scopeOffered {
                ChatCardButton(
                    title: localized("Allow for this run", table: "Chat"), fill: .surfaceMuted,
                    ink: .textPrimary, height: density.buttonHeight
                ) { onDecide(.allowForRun) }
                .disabled(isDeciding || !offersAllow || !fullTextGateOpen)
                .opacity(offersAllow && fullTextGateOpen ? 1 : 0.4)
                .accessibilityIdentifier("approval-row-allow-run")
                MaxTheme.text(
                    localized(
                        "Mac control only, until this run ends. Sending, deleting and payments still ask.",
                        table: "Chat"),
                    style: .caption, color: .textSecondary
                )
                .fixedSize(horizontal: false, vertical: true)
            }
            // The per-site Web offer (task 246), naming the exact
            // scheme://host it would store, as on the chat card.
            if offersAllow, let site = approval.alwaysAllowSite {
                ChatCardButton(
                    title: localized("Always allow \(site)", table: "Chat"),
                    fill: .surfaceMuted, ink: .textPrimary, height: density.buttonHeight
                ) { onDecide(.alwaysAllowSite) }
                .disabled(isDeciding || !fullTextGateOpen)
                .accessibilityIdentifier("approval-row-always-allow-site")
                MaxTheme.text(
                    localized(
                        "Only this exact address. Subdomains and the other scheme still ask, and you can remove it in Permissions.",
                        table: "Chat"
                    ),
                    style: .caption, color: .textSecondary
                )
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("approval-row-always-allow-site-note")
            }
        }
        .padding(density.padding)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
        .overlay {
            if isHighlighted {
                RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                    .strokeBorder(MaxTheme.ColorToken.statusBlue.color, lineWidth: 2)
                    .allowsHitTesting(false)
            }
        }
        .accessibilityIdentifier("approval-row-card")
    }

    /// Whether every cut full-text row was read whole (task 361).
    private var fullTextGateOpen: Bool {
        approvalFullTextGateOpen(
            approvalID: approval.id, details: approval.details ?? [], fullText: approval.fullText ?? []
        )
    }

    /// The categories and the relative time, as one caption line.
    private var metaLine: String {
        let categories = approvalCategoryLine(approval.categories, locale: .current)
        guard let date = approvalDisplayDate(approval) else { return categories }
        let time = relativeTimeText(date, now: .now, calendar: .current, locale: .current)
        return "\(categories) · \(time)"
    }
}

/// The card's words; the engine's English summary is never shown.
private struct ApprovalRowText: View {
    let approval: Approval
    let meta: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.verbatim(approvalListTitle(for: approval, locale: .current), style: .body)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            MaxTheme.verbatim(approvalSourceText(for: approval, locale: .current), style: .caption)
                .lineLimit(1)
            if !meta.isEmpty {
                MaxTheme.verbatim(meta, style: .caption)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
