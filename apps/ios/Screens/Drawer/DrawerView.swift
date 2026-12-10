import SwiftUI
import MaxKit

/// The drawer behind the menu button: the assistant's name, "Create space", the channels,
/// the side chats, and the footer with settings, search and compose.
struct DrawerView: View {

    let onClose: () -> Void
    let onSettings: () -> Void
    let onNewChat: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
            header
            createSpace
            list(title: "Channels", items: SampleData.channels)
            list(title: "Side chats", items: SampleData.sideChats)
            Spacer(minLength: 0)
            footer
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityElement(children: .contain)
    }

    private var header: some View {
        HStack(alignment: .top) {
            MaxTheme.text("Max", style: .screenTitle)
            Spacer()
            CircleIconButton(icon: .close, label: "Close the menu", action: onClose)
        }
    }

    private var createSpace: some View {
        Button {
            // The space editor lands with the spaces API.
        } label: {
            HStack(spacing: 12) {
                MaxIcon.plus.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                MaxTheme.text("Create space", style: .rowTitle)
                Spacer(minLength: 0)
            }
            .padding(MaxTheme.Spacing.listRowVertical)
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.bubble, style: .continuous)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Create space")
    }

    private func list(title: String, items: [SampleData.DrawerItem]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.text(title, style: .sectionHeader)
            VStack(spacing: 0) {
                ForEach(items) { item in
                    drawerRow(item)
                    if item.id != items.last?.id {
                        RowDivider()
                    }
                }
            }
        }
    }

    private func drawerRow(_ item: SampleData.DrawerItem) -> some View {
        Button {
            onClose()
        } label: {
            HStack(spacing: 12) {
                item.icon.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                MaxTheme.text(item.title, style: .body)
                Spacer(minLength: 0)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(item.title)
    }

    private var footer: some View {
        HStack(spacing: 12) {
            CircleIconButton(icon: .settings, label: "Open settings", action: onSettings)
            HStack(spacing: 8) {
                MaxIcon.search.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                MaxTheme.text("Search", style: .body)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Search")
            CircleIconButton(icon: .squarePen, label: "Start a new chat", action: onNewChat)
        }
    }
}
