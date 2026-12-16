import SwiftUI

/// Settings → Approvals, shared by the iPhone and the Mac: the decided
/// history of `ApprovalsSession` as the shared day-sectioned list, with
/// no card around it — the day headers already group the rows. It lists
/// no waiting row and decides nothing.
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
            ApprovalHistoryList(history: session.history)
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }
}
