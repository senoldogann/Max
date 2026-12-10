import SwiftUI
import MaxKit

/// A section header with its status dot, as the Goals screen needs.
struct SectionHeader: View {

    let title: String
    let dot: MaxTheme.ColorToken

    var body: some View {
        HStack(spacing: 8) {
            Circle()
                .fill(dot.color)
                .frame(width: MaxTheme.Spacing.sectionDotSize, height: MaxTheme.Spacing.sectionDotSize)
                .frame(width: MaxTheme.Spacing.sectionDotContainer, height: MaxTheme.Spacing.sectionDotContainer)
                .background(dot.color.opacity(MaxTheme.Spacing.sectionDotOpacity), in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(title, style: .sectionHeader)
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

/// A full-width row divider in the `separator` token.
struct RowDivider: View {
    var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.separator.color)
            .frame(height: 1)
            .accessibilityHidden(true)
    }
}
