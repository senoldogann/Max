import SwiftUI
import MaxKit

/// Ideas and the feed: the screen title, then sections of 56 pt illustration tiles with a two-line
/// title, a four-line subtitle and full-width dividers, under 28 pt semibold section titles.
///
/// The top chrome comes from the root view, as toolbar items.
struct FeedScreen: View {

    let title: String
    let sections: [SampleData.FeedSection]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                MaxTheme.verbatim(title, style: .screenTitle)
                ForEach(sections) { section in
                    VStack(alignment: .leading, spacing: 12) {
                        MaxTheme.verbatim(section.title, style: .screenTitle)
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
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.sectionGap)
        }
        .scrollIndicators(.hidden)
        .background(MaxTheme.ColorToken.background.color)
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
                    MaxTheme.verbatim(item.title, style: .rowTitle)
                        .lineLimit(2)
                    MaxTheme.verbatim(item.subtitle, style: .rowSubtitle)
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
