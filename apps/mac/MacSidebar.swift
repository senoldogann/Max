import MaxKit
import SwiftUI

/// The measures of the main window's sidebar rows, so the destinations, the
/// search field and the chats share one left edge.
enum MacSidebarMetrics {
    /// The inner padding between a row's selection fill and its content.
    static let rowPadding: CGFloat = 8
    /// A destination glyph, sized to sit beside 13 pt labels.
    static let iconSize: CGFloat = 18
    static let iconGap: CGFloat = 8
    /// Where every label in the sidebar starts, from the row's leading edge.
    static let labelInset: CGFloat = rowPadding + iconSize + iconGap
    static let destinationHeight: CGFloat = 32
    static let cornerRadius: CGFloat = 8
    /// The sidebar avatar is this share of the Appearance size, so the
    /// setting still scales it without the default taking the sidebar's top.
    static let avatarScale: CGFloat = 0.7
}

extension View {
    /// The quiet selection of `docs/design.md`: a `surfaceMuted` rounded
    /// fill behind the row, never the accent.
    func macSidebarSelection(_ isSelected: Bool) -> some View {
        background {
            if isSelected {
                RoundedRectangle(cornerRadius: MacSidebarMetrics.cornerRadius, style: .continuous)
                    .fill(MaxTheme.ColorToken.surfaceMuted.color)
            }
        }
    }
}

/// One sidebar destination: an 18 pt Lucide glyph and its title in a 32 pt
/// row, selected with the quiet fill, reachable with ⌘1 to ⌘6.
struct MacDestinationRow: View {
    let destination: Destination
    let isSelected: Bool
    let onSelect: () -> Void

    var body: some View {
        Button(action: onSelect) {
            HStack(spacing: MacSidebarMetrics.iconGap) {
                destination.icon.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: MacSidebarMetrics.iconSize, height: MacSidebarMetrics.iconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityHidden(true)
                MaxTheme.verbatim(destination.title, style: .body)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, MacSidebarMetrics.rowPadding)
            .frame(height: MacSidebarMetrics.destinationHeight)
            .macSidebarSelection(isSelected)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .keyboardShortcut(destination.shortcut, modifiers: .command)
        .accessibilityLabel(destination.title)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("sidebar-\(destination.rawValue)")
    }
}

/// Settings, pinned at the foot of the sidebar: the destinations and the
/// chats scroll above it, and the footer stays.
///
/// It is a `SettingsLink`, so it opens the app's one `Settings` scene window —
/// the same window the app menu's Settings item opens — instead of adding a
/// second settings entry point with behaviour of its own.
struct MacSidebarSettingsRow: View {
    var body: some View {
        SettingsLink {
            HStack(spacing: MacSidebarMetrics.iconGap) {
                MaxIcon.settings.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: MacSidebarMetrics.iconSize, height: MacSidebarMetrics.iconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityHidden(true)
                MaxTheme.verbatim(title, style: .body)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, MacSidebarMetrics.rowPadding)
            // The destinations set the Mac row size; this one keeps the design
            // language's 44 pt target as well, with the whole row as its hit
            // area, so the foot of the sidebar is as easy to click as the rows
            // above it.
            .frame(
                maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget,
                alignment: .leading
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(title)
        .accessibilityLabel(Text(verbatim: title))
        .accessibilityIdentifier("sidebar-settings")
        .padding(.bottom, 6)
    }

    /// The one word the row says, in the owner's language.
    private var title: String {
        String(localized: "Settings")
    }
}

/// The top of the sidebar: Max's avatar with the name pill over its bottom
/// edge, its dot in the avatar state's accent, and the run's status line in
/// its own capsule under it — the iPhone header, at sidebar size.
struct MacSidebarIdentity: View {
    let avatarState: AvatarState
    let statusLine: ChatStatusLine?
    /// Scrolls to the pending card; only the waiting caption calls it,
    /// and only while that caption shows (decision 3317).
    let onCaptionTap: (() -> Void)?
    let onReactionFinished: (AvatarState) -> Void
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        VStack(spacing: 6) {
            VStack(spacing: -MaxTheme.Spacing.namePillOverlap) {
                AvatarView(
                    state: avatarState,
                    size: (appearance.tokens.avatarDiameter * MacSidebarMetrics.avatarScale).rounded(),
                    background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
                    onReactionFinished: onReactionFinished
                )
                namePill
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text("Max"))
            if let statusLine {
                statusPill(statusLine)
            }
        }
        .padding(.top, 4)
        .padding(.bottom, 8)
        .frame(maxWidth: .infinity)
    }

    /// The status pill under the name. The waiting caption is a button
    /// that scrolls to the pending card it stands for; any other status
    /// is plain text.
    @ViewBuilder
    private func statusPill(_ statusLine: ChatStatusLine) -> some View {
        let pill = MaxTheme.verbatim(
            statusLine.text, style: .caption,
            color: statusLine.needsApproval ? .link : .textSecondary
        )
        .lineLimit(1)
        .padding(.horizontal, 10)
        .padding(.vertical, 3)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        if statusLine.scrollsToPendingCard, let onCaptionTap {
            Button(action: onCaptionTap) { pill }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(statusLine.text))
                .accessibilityHint(Text("Scrolls to the card"))
                .accessibilityIdentifier("sidebar-waiting-caption")
        } else {
            pill
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(Text(statusLine.text))
        }
    }

    private var namePill: some View {
        HStack(spacing: 6) {
            MaxTheme.text("Max", style: .namePill)
                .lineLimit(1)
            Circle()
                .fill(avatarState.accent.color)
                .frame(width: 6, height: 6)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 3)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .fixedSize()
    }
}
