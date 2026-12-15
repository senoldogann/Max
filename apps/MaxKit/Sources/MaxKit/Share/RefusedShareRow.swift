import Foundation
import MaxKitShare
import SwiftUI

/// The small table with the refused row's sentences. It lives
/// outside the main catalog for the same reason as the other
/// feature tables: the main catalog is too large for the upload
/// path this branch uses, so a feature keeps its own table.
private let shareTable = "ShareMessages"

/// How many refused shares the row lists before it counts the
/// rest: the row sits over the app, so it stays short, and
/// dismissing one brings the next into sight.
let refusedSharesShown = 3

/// The refused shares past the ones the row lists.
func refusedSharesHidden(count: Int) -> Int {
    max(0, count - refusedSharesShown)
}

/// Why a share is blocked, in the owner's words: its saved
/// drain state is corrupt or mismatched (task 673), so Max
/// cannot send it without risking a duplicate.
func shareBlockedReason() -> LocalizedStringResource {
    LocalizedStringResource(
        "Max could not read this share's saved state.",
        table: shareTable, bundle: .module
    )
}

/// Why a share was refused, in the owner's words: the stored
/// code localized, never the engine's English sentence. A code
/// this build does not know shows the generic line.
func shareRefusalReason(_ code: ShareRefusalCode) -> LocalizedStringResource {
    switch code {
    case .providerRefused:
        LocalizedStringResource(
            "Max's model provider could not read this share.",
            table: shareTable, bundle: .module
        )
    case .tooLarge:
        LocalizedStringResource(
            "This share is over Max's 20 MB limit for one message.",
            table: shareTable, bundle: .module
        )
    case .unsupportedType:
        LocalizedStringResource(
            "Max can't take this file type.",
            table: shareTable, bundle: .module
        )
    case .unavailable:
        LocalizedStringResource(
            "The chat this share was for is no longer available.",
            table: shareTable, bundle: .module
        )
    default:
        LocalizedStringResource(
            "Max could not send this share.",
            table: shareTable, bundle: .module
        )
    }
}

/// The "Could not share" row at the top of each app's root
/// (tasks 444, 673): one card listing the shares that cannot
/// send — refused by maxd, or blocked on corrupt saved state —
/// oldest first, each with what it was and why, Try again only
/// where a refusal can pass, and a Dismiss that drops the
/// share. One row in both apps, read from the one coordinator,
/// so a dismissal in one Mac window clears it in the others.
public struct RefusedShareRow: View {
    let coordinator: ShareDrainCoordinator
    /// Shares whose retry is in flight, so a second tap cannot
    /// queue a second replay behind the first.
    @State private var retrying: Set<UUID> = []

    public init(coordinator: ShareDrainCoordinator) {
        self.coordinator = coordinator
    }

    public var body: some View {
        if !coordinator.problems.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                header
                ForEach(coordinator.problems.prefix(refusedSharesShown)) { share in
                    Divider()
                    item(share)
                }
                let hidden = refusedSharesHidden(count: coordinator.problems.count)
                if hidden > 0 {
                    MaxTheme.text(
                        LocalizedStringResource(
                            "+\(hidden) more", table: shareTable, bundle: .module
                        ),
                        style: .caption, color: .textSecondary
                    )
                    .accessibilityIdentifier("share-refused-more")
                }
            }
            .padding(12)
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            )
            .overlay {
                RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                    .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, MaxTheme.Spacing.chromeTopPadding)
            .accessibilityIdentifier("share-refused")
            .onAppear { coordinator.refreshProblems() }
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            ChatCardIcon(icon: .share)
            MaxTheme.text(
                LocalizedStringResource(
                    "Could not share", table: shareTable, bundle: .module
                ),
                style: .rowTitle
            )
            Spacer(minLength: 0)
        }
    }

    private func item(_ share: ShareProblem) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            // The summary is the owner's own file name, link or
            // words: verbatim, never a link or Markdown.
            MaxTheme.verbatim(share.summary, style: .rowTitle)
                .lineLimit(1)
                .truncationMode(.middle)
            MaxTheme.text(
                share.refusal.map { shareRefusalReason($0.code) }
                    ?? shareBlockedReason(),
                style: .caption, color: .textSecondary
            )
            HStack(spacing: 12) {
                // A blocked share has no Try again: replaying it
                // could duplicate a share maxd already holds.
                if share.refusal?.retryable == true {
                    retryButton(share)
                }
                dismissButton(share)
                Spacer(minLength: 0)
            }
        }
        .accessibilityIdentifier("share-refused-\(share.id.uuidString)")
    }

    /// Try again, only where the refusal can pass and a client
    /// is bound to send it; offline it waits, dimmed, instead
    /// of vanishing and promising nothing.
    private func retryButton(_ share: ShareProblem) -> some View {
        Button {
            retrying.insert(share.id)
            Task {
                await coordinator.retry(share.id)
                retrying.remove(share.id)
            }
        } label: {
            MaxTheme.text(
                LocalizedStringResource(
                    "Try again", table: shareTable, bundle: .module
                ),
                style: .namePill, color: .background
            )
            .padding(.horizontal, 14)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .background(MaxTheme.ColorToken.userBubble.color, in: Capsule())
        }
        .buttonStyle(.plain)
        .disabled(!coordinator.canRetry || retrying.contains(share.id))
        .opacity(coordinator.canRetry ? 1 : 0.4)
        .accessibilityLabel(
            String(
                localized: "Try again: \(share.summary)",
                table: shareTable, bundle: .module
            )
        )
        .accessibilityIdentifier("share-refused-retry-\(share.id.uuidString)")
    }

    /// Dismiss drops the share and its files for good, so it
    /// is a readable word, not an icon.
    private func dismissButton(_ share: ShareProblem) -> some View {
        Button {
            Task { await coordinator.dismiss(share.id) }
        } label: {
            MaxTheme.text(
                LocalizedStringResource(
                    "Dismiss", table: shareTable, bundle: .module
                ),
                style: .namePill, color: .textSecondary
            )
            .padding(.horizontal, 14)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(
            String(
                localized: "Dismiss share \(share.summary)",
                table: shareTable, bundle: .module
            )
        )
        .accessibilityIdentifier("share-refused-dismiss-\(share.id.uuidString)")
    }
}
