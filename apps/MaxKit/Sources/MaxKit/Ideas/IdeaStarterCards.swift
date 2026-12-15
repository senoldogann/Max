import SwiftUI

/// The fixed categories below the personal ideas. Each starter is a row in a
/// quiet surface card; selecting one asks the host to open a new chat with
/// that prompt, without sending it.
public struct IdeaStarterCards: View {
    private let onOpen: (IdeaStarter) -> Void

    public init(onOpen: @escaping (IdeaStarter) -> Void) {
        self.onOpen = onOpen
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ForEach(IdeaStarterCatalog.categories) { category in
                VStack(alignment: .leading, spacing: 12) {
                    HStack(spacing: 8) {
                        category.icon.view(size: 20)
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        MaxTheme.verbatim(category.title, style: .sectionHeader)
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityAddTraits(.isHeader)

                    VStack(spacing: 0) {
                        ForEach(category.starters) { starter in
                            IdeaStarterRow(starter: starter) {
                                onOpen(starter)
                            }
                            if starter.id != category.starters.last?.id {
                                RowDivider()
                                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                            }
                        }
                    }
                    .background(
                        MaxTheme.ColorToken.surface.color,
                        in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                    )
                    .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous))
                }
            }
        }
    }
}

private struct IdeaStarterRow: View {
    let starter: IdeaStarter
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    MaxTheme.verbatim(starter.title, style: .rowTitle)
                    MaxTheme.verbatim(starter.prompt, style: .rowSubtitle)
                        .lineLimit(3)
                }
                Spacer(minLength: 0)
                MaxIcon.squarePen.view(size: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, minHeight: 56, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityHint(Text(localized("Opens a new chat with this prompt", table: "Ideas")))
        .accessibilityIdentifier("idea-starter-\(starter.id)")
    }
}
