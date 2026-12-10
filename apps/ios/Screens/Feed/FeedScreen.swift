import SwiftUI
import MaxKit

/// Ideas and the feed: 56 pt illustration tiles, a two-line title, a four-line subtitle and
/// full-width dividers, under 28 pt semibold section titles.
struct FeedScreen: View {

    var onMenu: () -> Void = {}
    var onContext: () -> Void = {}

    var body: some View {
        ScreenChrome(onMenu: onMenu, onContext: onContext) {
            ForEach(SampleData.feedSections.indices, id: \.self) { index in
                let section = SampleData.feedSections[index]
                VStack(alignment: .leading, spacing: 12) {
                    MaxTheme.text(section.title, style: .screenTitle)
                    VStack(spacing: 0) {
                        ForEach(section.items) { item in
                            FeedRow(item: item)
                            if item.id != section.items.last?.id {
                                RowDivider()
                            }
                        }
                    }
                }
            }
        }
    }
}

/// One feed row: the illustration tile, the title and the subtitle.
struct FeedRow: View {

    let item: SampleData.FeedItem

    var body: some View {
        Button {
            // The reader lands with the feed API.
        } label: {
            HStack(alignment: .top, spacing: 12) {
                FeedIllustration(icon: item.icon)
                VStack(alignment: .leading, spacing: 6) {
                    MaxTheme.text(item.title, style: .rowTitle)
                        .lineLimit(2)
                    MaxTheme.text(item.subtitle, style: .rowSubtitle)
                        .lineLimit(4)
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(item.title). \(item.subtitle)")
    }
}

/// The 56 pt illustration placeholder until the real illustrations land.
struct FeedIllustration: View {

    let icon: MaxIcon

    var body: some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            .frame(width: MaxTheme.Spacing.leadingAvatarSize, height: MaxTheme.Spacing.leadingAvatarSize)
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: 16, style: .continuous)
            )
            .accessibilityHidden(true)
    }
}
