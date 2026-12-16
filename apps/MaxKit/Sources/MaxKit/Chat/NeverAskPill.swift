import SwiftUI

/// The Never ask indicator (tasks 830, 933): green dot and name
/// on a soft green capsule, a state never a control. Checking
/// keeps the green (the mode may be on) under its own identifier;
/// words are `textPrimary` (green on the tint is ~4.3:1).
struct NeverAskPill: View {
    let indicator: NeverAskIndicator

    @Environment(\.locale) private var locale

    private var title: String {
        indicator == .checking
            ? neverAskCheckingTitle(locale: locale) : neverAskTitle(locale: locale)
    }

    var body: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(MaxTheme.ColorToken.statusGreen.color)
                .frame(width: 7, height: 7)
            MaxTheme.verbatim(title, style: .caption, color: .textPrimary)
                .lineLimit(1)
                .fixedSize()
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(
            MaxTheme.ColorToken.statusGreen.color.opacity(0.12), in: Capsule()
        )
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: title))
        .accessibilityIdentifier(
            indicator == .checking ? "composer-never-ask-checking" : "composer-never-ask-pill"
        )
    }
}
