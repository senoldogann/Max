import SwiftUI

/// Settings → Approvals, shared by the iPhone and the Mac: the past
/// decisions, newest first, each with the connector or app icon and the
/// site or app it touched. The rows are the decided history of
/// `ApprovalsSession`, the same list the profile segment and the Mac
/// inspector draw under the waiting approvals; this screen is where the
/// owner reads it on its own, so it lists no waiting row and decides
/// nothing.
public struct ApprovalHistoryScreen: View {
    @State private var session: ApprovalsSession

    @MainActor
    public init(client: MaxClient) {
        _session = State(initialValue: ApprovalsSession(client: client))
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                content
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: 620)
            .frame(maxWidth: .infinity, alignment: .center)
        }
        .scrollIndicators(.hidden)
        .accessibilityIdentifier("approval-history")
        .task { await session.load() }
        .refreshable { await session.load() }
    }

    @ViewBuilder
    private var content: some View {
        if session.isLoading && !session.hasLoaded {
            ProgressView()
                .frame(maxWidth: .infinity)
                .padding(.top, 48)
                .accessibilityLabel(Text(localized("Loading approvals", table: "Approvals")))
        } else if let errorText = session.errorText, !session.hasLoaded {
            MaxStateView(
                icon: .alert, title: localized("Couldn’t load approvals", table: "Approvals"),
                failure: errorText, action: retry
            )
        } else {
            if let errorText = session.errorText {
                MaxInlineError(message: errorText, action: retry)
            }
            if session.history.isEmpty {
                MaxTheme.text(localized("No approvals yet.", table: "Approvals"), style: .rowSubtitle)
                    .padding(.top, 12)
            } else {
                SettingsCard {
                    ForEach(session.history) { approval in
                        if approval.id != session.history.first?.id {
                            SettingsDivider()
                        }
                        ApprovalHistoryRow(approval: approval)
                    }
                }
            }
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }
}

/// One past decision: the connector or app bare icon, the localized question,
/// the site or app it touched when the engine named one, and the status
/// with when it was decided after its dot.
private struct ApprovalHistoryRow: View {
    let approval: Approval

    var body: some View {
        let presentation = approvalRowPresentation(for: approval)
        return HStack(alignment: .top, spacing: 12) {
            ChatCardIcon(icon: presentation.icon)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(
                    approvalListTitle(for: approval, locale: .current), style: .body
                )
                if let target = approvalTargetText(for: approval) {
                    MaxTheme.verbatim(target, style: .caption)
                        .lineLimit(1)
                }
                HStack(spacing: 6) {
                    Circle()
                        .fill(presentation.statusDot.color)
                        .frame(width: 6, height: 6)
                        .accessibilityHidden(true)
                    MaxTheme.verbatim(
                        approvalStatusLine(
                            for: approval, now: .now, calendar: .current, locale: .current
                        ),
                        style: .caption
                    )
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 12)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("approval-history-row-\(approval.id)")
    }
}
