import SwiftUI
import MaxKit

/// One destination in the drawer's "TABS" list.
struct DrawerTab: Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let icon: MaxIcon
}

/// The drawer behind the menu button: the assistant's name, the tabs, "Create space", the
/// channels, the side chats, and the footer with settings, search and compose.
///
/// See `docs/design.md`, "Drawer (menu)". The drawer slides over the chat from the left.
struct DrawerView: View {

    let tabs: [DrawerTab]
    let selectedID: String
    let onSelect: (String) -> Void
    let onSettings: () -> Void
    let onNewChat: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: MaxTheme.Spacing.drawerSectionGap) {
            MaxTheme.text("Max", style: .profileName)
            VStack(alignment: .leading, spacing: 8) {
                MaxTheme.text("Tabs", style: .sectionHeader)
                VStack(spacing: 0) {
                    ForEach(tabs) { tab in
                        tabRow(tab)
                    }
                }
            }
            createSpace
            sideChats
            Spacer(minLength: 0)
            footer
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
    }

    /// One destination: a 40 pt row in a 44 pt touch target, with the current one in a
    /// `surfaceMuted` capsule that reaches past the icon on the left and stops short on the right.
    private func tabRow(_ tab: DrawerTab) -> some View {
        Button {
            onSelect(tab.id)
        } label: {
            HStack(spacing: MaxTheme.Spacing.drawerRowSpacing) {
                tab.icon.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: MaxTheme.Spacing.drawerIconColumn, alignment: .leading)
                MaxTheme.text(tab.title, style: .body)
                Spacer(minLength: 0)
            }
            .frame(height: MaxTheme.Spacing.drawerRowHeight)
            .background {
                if tab.id == selectedID {
                    Capsule()
                        .fill(MaxTheme.ColorToken.surfaceMuted.color)
                        .padding(.leading, -DrawerMetrics.selectedHighlightLeadingOverhang)
                        .padding(.trailing, DrawerMetrics.selectedHighlightTrailingInset)
                }
            }
            .frame(height: DrawerMetrics.rowTouchHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(tab.title)
        .accessibilityAddTraits(tab.id == selectedID ? [.isSelected] : [])
    }

    /// "Create space" and the paragraph under it, between full-width dividers.
    private var createSpace: some View {
        VStack(alignment: .leading, spacing: 8) {
            RowDivider()
            Button {
                // The space editor lands with the spaces API.
            } label: {
                HStack(spacing: MaxTheme.Spacing.drawerRowSpacing) {
                    MaxIcon.squarePlus.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .frame(width: MaxTheme.Spacing.drawerIconColumn, alignment: .leading)
                    MaxTheme.text("Create space", style: .body)
                    Spacer(minLength: 0)
                }
                .frame(height: MaxTheme.Spacing.drawerRowHeight)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Create space")
            MaxTheme.text(
                "Spaces keep the tabs for one task together.",
                style: .rowSubtitle,
                color: .textSecondary
            )
        }
    }

    /// "SIDE CHATS" and its caption. No channels and no side chats exist yet, so
    /// "CHANNELS" shows no rows and the caption is all this section has.
    private var sideChats: some View {
        VStack(alignment: .leading, spacing: 8) {
            RowDivider()
            MaxTheme.text("Side chats", style: .sectionHeader)
            MaxTheme.text("Chats you start show up here.", style: .rowSubtitle, color: .textSecondary)
        }
    }

    private var footer: some View {
        HStack(spacing: 12) {
            CircleIconButton(
                icon: .settings,
                label: "Open settings",
                diameter: drawerButtonSize,
                action: onSettings
            )
            HStack(spacing: 8) {
                MaxIcon.search.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                MaxTheme.text("Search", style: .body, color: .textSecondary)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 14)
            .frame(height: drawerButtonSize)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Search")
            CircleIconButton(
                icon: .squarePen,
                label: "Start a new chat",
                diameter: drawerButtonSize,
                action: onNewChat
            )
        }
    }

    /// The footer circles, at the sheet's 44 pt size.
    private var drawerButtonSize: CGFloat { 44 }
}
